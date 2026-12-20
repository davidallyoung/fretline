#include <ATen/ATen.h>
#include <torch/cuda.h>
#include <cmath>
#include <cstring>
#include <unordered_map>

namespace {
using at::Tensor;
using std::string;
using std::vector;
using std::to_string;
constexpr int fft = 2048;
constexpr int step = 512;
constexpr int bands = 62;

struct Mega {
    const at::Device device{torch::cuda::is_available() ? at::kCUDA : at::kCPU};
    const at::ScalarType decoder = device.is_cuda() ? at::kHalf : at::kFloat;
    const Tensor window = at::hann_window(fft, at::device(device));
    std::unordered_map<string, Tensor> weights;
    Tensor spectrum;
    vector<Tensor> features;

    Tensor project(const Tensor& x, const string& layer) const {
        auto bias = weights.find(layer + ".bias");
        return at::linear(x, weights.at(layer + ".weight"),
                          bias == weights.end() ? Tensor{} : bias->second);
    }

    Tensor normalize(const Tensor& x, const string& layer) const {
        auto& gamma = weights.at(layer + ".gamma");
        auto norm = at::linalg_vector_norm(x, 2, {-1}, true).clamp_min_(1e-12);
        return x / norm * std::sqrt(double(gamma.size(0))) * gamma;
    }

    Tensor transform(const Tensor& x, const string& layer) const {
        const auto attention = layer + ".layers.0.0";
        auto input = normalize(x, attention + ".norm");
        auto qkv = project(input, attention + ".to_qkv")
            .reshape({x.size(0), x.size(1), 3, 8, 64})
            .permute({2, 0, 3, 1, 4}).unbind(0);
        auto pos = at::arange(x.size(1), at::dtype(at::kFloat).device(device)).unsqueeze(1);
        auto angles = (pos * weights.at(attention + ".rotary_embed.freqs")).repeat_interleave(2, 1);
        auto cosine = angles.cos(), sine = angles.sin();
        auto rotate = [&](const Tensor& t) {
            auto pair = t.reshape({x.size(0), 8, x.size(1), 32, 2}).unbind(-1);
            auto rotated = at::stack({-pair[1], pair[0]}, -1).flatten(-2);
            return (t * cosine + rotated * sine).contiguous();
        };
        auto attended = at::scaled_dot_product_attention(rotate(qkv[0]), rotate(qkv[1]), qkv[2]);
        auto gates = project(input, attention + ".to_gates").transpose(1, 2).unsqueeze(-1).sigmoid();
        auto gated = (attended * gates).transpose(1, 2).flatten(2);
        auto residual = project(gated, attention + ".to_out.0") + x;
        const auto ff = layer + ".layers.0.1.net";
        auto hidden = at::gelu(project(normalize(residual, ff + ".0"), ff + ".1"));
        return project(hidden, ff + ".4") + residual;
    }

    void encode(const Tensor& stereo) {
        spectrum = at::stft(stereo.to(device), fft, step, fft, window, true, "reflect", false, true, true);
        auto input = at::view_as_real(spectrum.permute({2, 1, 0})).reshape({spectrum.size(2), -1});
        vector<Tensor> encoded;
        int64_t offset = 0;
        for (int i = 0; i < bands; ++i) {
            auto name = "band_split.to_features." + to_string(i);
            auto width = weights.at(name + ".0.gamma").size(0);
            auto band = input.narrow(-1, offset, width);
            encoded.push_back(project(normalize(band, name + ".0"), name + ".1"));
            offset += width;
        }
        auto x = at::stack(encoded, 1);
        for (int block = 0; block < 12; ++block) {
            auto name = "layers." + to_string(block);
            auto time = transform(x.transpose(0, 1), name + ".0");
            x = transform(time.transpose(0, 1), name + ".1");
        }
        features = normalize(x, "final_norm").to(decoder).unbind(1);
    }

    Tensor mask(int stem) const {
        auto prefix = "mask_estimators." + to_string(stem) + ".to_freqs.";
        vector<Tensor> outputs;
        for (int i = 0; i < bands; ++i) {
            auto name = prefix + to_string(i) + ".0";
            auto hidden = project(features.at(i), name + ".0").tanh();
            outputs.push_back(at::glu(project(hidden, name + ".2"), -1));
        }
        return at::cat(outputs, -1);
    }

    Tensor decode(int first, int count, int frames) const {
        vector<Tensor> masks;
        for (int i = 0; i < count; ++i) masks.push_back(mask(first + i));
        auto complex = at::view_as_complex(at::stack(masks).to(at::kFloat)
            .reshape({count, spectrum.size(2), -1, 2, 2}));
        auto estimates = complex.permute({0, 3, 2, 1}) * spectrum;
        return at::istft(estimates.flatten(0, 1), fft, step, fft, window, true, false, true, frames)
            .cpu().contiguous();
    }
};

template <typename Function>
const char* checked(Function f) noexcept {
    static thread_local char message[2048];
    try {
        c10::InferenceMode mode;
        f();
        return nullptr;
    } catch (const std::exception& e) {
        std::snprintf(message, sizeof(message), "%s", e.what());
        return message;
    } catch (...) {
        return "LibTorch inference failed";
    }
}
}

extern "C" bool mega_cuda() noexcept {
    try { return torch::cuda::is_available(); }
    catch (...) { return false; }
}

extern "C" const char* mega_create(Mega** out) noexcept {
    return checked([&]{ *out = new Mega(); });
}

extern "C" void mega_free(Mega* m) noexcept { delete m; }

extern "C" void mega_clear_audio(Mega* m) noexcept {
    m->spectrum.reset();
    m->features.clear();
}

extern "C" const char* mega_weight(Mega* m, const char* name, const int64_t* shape,
                                   size_t rank, bool half, const void* data, size_t bytes) noexcept {
    return checked([&]{
        auto t = at::empty({shape, rank}, half ? at::kHalf : at::kFloat);
        TORCH_CHECK(t.nbytes() == bytes, "Incorrect weight size");
        std::memcpy(t.data_ptr(), data, bytes);
        auto type = std::strncmp(name, "mask_estimators.", 16) == 0 ? m->decoder : at::kFloat;
        m->weights.emplace(name, t.to(m->device, type));
    });
}

extern "C" const char* mega_encode(Mega* m, float* data, int frames) noexcept {
    return checked([&]{ m->encode(at::from_blob(data, {2, frames}, at::kFloat)); });
}

extern "C" const char* mega_decode(Mega* m, int first, int count, int frames, float* out) noexcept {
    return checked([&]{
        auto wave = m->decode(first, count, frames);
        TORCH_CHECK(wave.numel() == count * 2 * frames, "Incorrect output size");
        std::memcpy(out, wave.data_ptr<float>(), wave.nbytes());
    });
}
