"""Self-contained browser playback shared by passage and whole-song reports."""
from base64 import b64encode
import json

from fretline.paths import ROOT


def filter_name(value):
    return {0: "All detections", .5: "Balanced (0.5)", .6: "Strong only (0.6)"}[value]


def preview(placed, start, end, tuning, capo):
    """Convert absolute placed notes to the player's clip clock and stop at string reuse."""
    ordered = sorted(placed, key=lambda n: -n["start"])
    next_start = {}
    notes = []
    for n in ordered:
        string = n["string"]
        stop = min(n["end"], next_start.get(string, n["end"]))
        next_start[string] = n["start"]
        notes.append(dict(string=string, fret=n["fret"], start=n["start"] - start, stop=stop - start))
    return [[dict(notes=notes)], end - start, tuning, capo]


def page(title, body, tabs):
    template = """<!doctype html><meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fretline · TITLE</title>
<style>
body{max-width:1080px;margin:2em auto;padding:0 1rem 6rem;font:16px/1.5 system-ui;color:#183238}
h1{font-size:2.2rem;letter-spacing:-.04em;margin:.15em 0}h2{margin:1.35em 0 .25em;letter-spacing:-.025em}
p{margin:.55em 0 1em;color:#40585c}header{font-weight:700;color:#087664;letter-spacing:.07em;font-size:.83rem}
thead{background:#edf5f4}section{overflow:auto}a{color:#07695e}nav{margin:1em 0}
table{font-variant-numeric:tabular-nums;width:100%;font-size:.9rem;border-collapse:collapse}
td,th{padding:.34em .65em;border-bottom:1px solid #ddd;text-align:right}th:first-child{text-align:left}
.regressed{background:#ffe4dc}.improved{background:#daf5eb}
button,summary{cursor:pointer;color:#145c70;font-weight:bold}
button{background:#eff8f9;border:1px solid #8eb1b7;padding:.4em .65em;border-radius:.3em;margin:.15em}
button:hover,button.active{color:white;background:#145c70}
details{padding:.6em;border:1px solid #cddbdd;margin:.45em 0;overflow:auto}
audio{position:fixed;bottom:1rem;left:10%;width:80%}
</style><header>FRETLINE &nbsp; / &nbsp; LOCAL BENCHMARK</header><h1>TITLE</h1>
<audio controls hidden></audio><script type="module">
import {synthesizeTab} from 'TAB_MODULE';
const tabs = TAB_DATA, urls = [];
document.addEventListener('click',e=>{
 const {audio,tab,pos}=e.target.dataset;
 if(pos!==undefined){
   const a=document.querySelector('audio');
   a.hidden=false;
   document.querySelector('button.active')?.classList.remove('active');
   e.target.classList.add('active');
   const src=audio || (urls[tab]??=synthesizeTab(...tabs[tab]).url);
   a.src=src+'#t='+pos+','+(Number(pos)+Number(e.target.dataset.length||1.4));
   a.play();
 }
});
</script>"""
    # Embed the studio's synthesizer so replay also works on file://, offline.
    def module(data):
        return "data:text/javascript;base64," + b64encode(data).decode()
    music = module((ROOT / "static/music.js").read_bytes())
    tab = (ROOT / "static/tablature.js").read_bytes().replace(b"./music.js", music.encode())
    template = template.replace("TITLE", title).replace("TAB_MODULE", module(tab))
    return template.replace("TAB_DATA", json.dumps(tabs).replace("<", "\\u003c")) + "\n".join(body)
