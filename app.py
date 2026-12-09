import threading
import webbrowser
from flask import Flask, request, render_template_string
from pipeline import find_code, combine_code, save_output

app = Flask(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>CodeScout</title>
<style>
body{background:#0f1419;color:#e6e6e6;font-family:Segoe UI,Arial,sans-serif;margin:0}
.wrap{max-width:900px;margin:0 auto;padding:32px 20px}
h1{margin:0;font-size:34px} .sub{color:#9aa4b2;margin:6px 0 24px}
textarea{width:100%;height:90px;background:#1a212b;color:#e6e6e6;border:1px solid #2d3745;border-radius:8px;padding:12px;font-size:16px;box-sizing:border-box}
button{background:#3b82f6;color:white;border:0;border-radius:8px;padding:10px 20px;font-size:16px;cursor:pointer;margin-top:10px}
label{display:block;margin-top:10px;color:#9aa4b2}
pre{background:#1a212b;border:1px solid #2d3745;border-radius:8px;padding:14px;overflow:auto;font-size:14px}
.card{background:#1a212b;border:1px solid #2d3745;border-radius:8px;padding:12px;margin:16px 0}
.ok{color:#22c55e;font-weight:bold} .warn{color:#f59e0b;font-weight:bold} .err{color:#ef4444}
a{color:#60a5fa} h3{margin-top:28px} li{margin:6px 0}
</style></head><body><div class="wrap">
<h1>CodeScout</h1>
<p class="sub">Describe the code you need. We find it in open-source projects, test it, and give you only what you need, with credit to the authors.</p>
<form method="post" onsubmit="document.getElementById('go').textContent='Searching... (can take a minute)'">
<textarea name="request" placeholder="e.g. a function to validate email addresses" required>{{ req }}</textarea>
<label><input type="checkbox" name="beta" {% if beta %}checked{% endif %}> Combine code from several projects (Beta)</label>
<button id="go" type="submit">Find code</button>
</form>
{% if logs %}<h3>What the agents did</h3><pre>{% for l in logs %}{{ l }}
{% endfor %}</pre>{% endif %}
{% if data %}
{% if data.ok %}
{% set r = data.result %}
<div class="card"><span class="{{ 'ok' if r.test.passed else 'warn' }}">{{ 'TESTED' if r.test.passed else 'NOT FULLY VERIFIED' }}</span> - {{ r.test.summary }}</div>
{% if data.warning %}<p class="warn">{{ data.warning }}</p>{% endif %}
<h3>Your code</h3>
<button onclick="navigator.clipboard.writeText(document.getElementById('code').innerText)">Copy code</button>
<pre id="code">{{ r.code }}</pre>
<h3>Credits</h3>
<ul>{% for s in r.sources %}<li><a href="{{ s.url }}" target="_blank">{{ s.repo }}</a> by {{ s.author }} - License: {{ s.license }}</li>{% endfor %}</ul>
<p class="sub">Saved to the output folder: result.py and CREDITS.md</p>
{% if data.ranked %}<h3>Top repositories found</h3>
<ul>{% for x in data.ranked %}<li><a href="{{ x.url }}" target="_blank">{{ x.name }}</a> - rating {{ x.score }}/5 - {{ x.stars }} GitHub stars - {{ x.license }}</li>{% endfor %}</ul>{% endif %}
{% else %}<p class="err">{{ data.error }}</p>{% endif %}
{% endif %}
</div></body></html>"""


@app.route("/", methods=["GET", "POST"])
def home():
    data, logs, req, beta = None, [], "", False
    if request.method == "POST":
        req = request.form.get("request", "").strip()
        beta = request.form.get("beta") == "on"
        if req:
            runner = combine_code if beta else find_code
            data = runner(req, logs.append)
            if data.get("ok"):
                save_output(data["result"])
    return render_template_string(PAGE, req=req, beta=beta, logs=logs, data=data)


if __name__ == "__main__":
    threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
    app.run(port=5000, debug=False)
