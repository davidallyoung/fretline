#include <ATen/ATen.h>
#include <torch/cuda.h>
#include <cstring>
#include <unordered_map>

namespace {
using at::Tensor;

struct Detector {
    std::unordered_map<std::string, Tensor> weights;
    at::Device device;

    Detector(bool crepe) : device(crepe && torch::cuda::is_available() ? at::kCUDA : at::kCPU) {}

    Tensor norm(const Tensor& x, const std::string& layer, double eps = 1e-5) const {
        return at::batch_norm(x, weights.at(layer + ".weight"), weights.at(layer + ".bias"),
                              weights.at(layer + ".running_mean"), weights.at(layer + ".running_var"),
                              false, 0, eps, true);
    }

    Tensor crepe(const Tensor& input) const {
        auto x = input.to(device);
        x = x - x.mean({1}, true);
        x = x / x.std({1}, true, true).clamp_min(1e-10);
        x = x.reshape({input.size(0), 1, 1024, 1});
        for (int i = 1; i <= 6; ++i) {
            auto layer = "conv" + std::to_string(i);
            x = at::constant_pad_nd(x, {0, 0, i == 1 ? 254 : 31, i == 1 ? 254 : 32});
            x = at::conv2d(x, weights.at(layer + ".weight"), weights.at(layer + ".bias"),
                           {i == 1 ? 4 : 1, 1}).relu();
            x = norm(x, layer + "_BN", 0.0010000000474974513);
            x = at::max_pool2d(x, {2, 1}, {2, 1});
        }
        x = x.permute({0, 2, 1, 3}).reshape({input.size(0), 2048});
        return at::linear(x, weights.at("classifier.weight"), weights.at("classifier.bias")).sigmoid();
    }

    Tensor guitar(const Tensor& input, int index) const {
        auto prefix = std::to_string(index) + ".";
        auto conv = [&](const Tensor& x, const std::string& layer, int h = 0, int w = 0) {
            auto b = weights.find(layer + ".bias");
            auto bias = b == weights.end() ? Tensor() : b->second;
            return at::conv2d(x, weights.at(layer + ".weight"), bias, {1, 1}, {h, w},
                              {h ? h : 1, w ? w : 1});
        };
        auto x = input.permute({0, 3, 1, 2});
        x = at::silu(norm(conv(x, prefix + "0", 1, 1), prefix + "1"));
        int block = 3;
        auto residual = [&](int h, int w) {
            auto base = prefix + std::to_string(block++) + ".layer.";
            auto y = at::silu(norm(conv(x, base + "0", h, w), base + "1"));
            x = at::silu(x + norm(conv(y, base + "3"), base + "4"));
        };
        residual(1, 1);
        residual(2, 3);
        residual(4, 7);
        if (index == 2) {
            residual(8, 12);
            residual(8, 5);
        } else {
            residual(6, 12);
        }
        residual(3, 4);
        residual(1, 1);
        auto logits = conv(x, prefix + std::to_string(block));
        return logits.narrow(1, 0, index == 2 ? 1 : 2).sigmoid();
    }
};

template<typename F>
const char* checked(F fn) noexcept {
    static thread_local std::string error;
    try {
        c10::InferenceMode guard;
        fn();
        return nullptr;
    } catch (const std::exception& e) {
        error = e.what();
        return error.c_str();
    } catch (...) {
        return "Unknown LibTorch detector error";
    }
}
}

extern "C" const char* detect_create(Detector** model, bool crepe, bool* gpu) {
    return checked([&] {
        *model = new Detector(crepe);
        *gpu = (*model)->device.is_cuda();
    });
}

extern "C" void detect_destroy(Detector* model) {
    delete model;
}

extern "C" const char* detect_weight(Detector* model, const char* name, const int64_t* dims,
                                    size_t rank, const uint8_t* bytes, size_t length) {
    return checked([&] {
        auto t = at::empty(at::IntArrayRef(dims, rank), at::kFloat);
        TORCH_CHECK(t.nbytes() == length, "Bad weight size");
        std::memcpy(t.data_ptr(), bytes, length);
        model->weights.emplace(name, t.to(model->device));
    });
}

extern "C" const char* detect_run(const Detector* model, int index, int64_t size,
                                 float* data, float* out, size_t count) {
    return checked([&] {
        auto result = index < 0
            ? model->crepe(at::from_blob(data, {size, 1024}, at::kFloat))
            : model->guitar(at::from_blob(data, {1, size, 66, index == 2 ? 64 : 48}, at::kFloat), index);
        result = result.cpu().contiguous();
        TORCH_CHECK(static_cast<size_t>(result.numel()) == count, "Bad prediction size");
        std::memcpy(out, result.data_ptr<float>(), count * sizeof(float));
    });
}
