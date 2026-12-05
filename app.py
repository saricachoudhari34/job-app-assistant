import io

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file

load_dotenv()

from exporter import TEMPLATES, resume_filename, to_docx, to_pdf  # noqa: E402
from jobfetch import FetchError, fetch_job  # noqa: E402
from matcher import analyze  # noqa: E402
from resume_parser import extract_text  # noqa: E402
from tailor import llm_tailor, rule_based_suggestions  # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB uploads


def read_inputs():
    resume = request.form.get("resume", "").strip()
    jd = request.form.get("jd", "").strip()
    f = request.files.get("resume_file")
    if f and f.filename:
        resume = extract_text(f.filename, f.read()).strip()
    if len(resume) < 50:
        raise ValueError("Please provide your resume (paste text or upload a file).")
    if len(jd) < 50:
        raise ValueError("Please paste the full job description, or fetch it from a link.")
    return resume, jd


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    try:
        resume, jd = read_inputs()
        return jsonify(analyze(resume, jd))
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/tailor", methods=["POST"])
def api_tailor():
    try:
        resume, jd = read_inputs()
        analysis = analyze(resume, jd)
        tailored, gaps, err = llm_tailor(resume, jd, analysis)
        return jsonify({
            "analysis": analysis,
            "suggestions": rule_based_suggestions(resume, analysis),
            "tailored_resume": tailored,
            "tailored_analysis": analyze(tailored, jd) if tailored else None,
            "gaps": gaps,
            "ai_note": err,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/fetch-jd", methods=["POST"])
def api_fetch_jd():
    url = (request.get_json(silent=True) or {}).get("url", "")
    if not url.strip():
        return jsonify({"error": "Paste a job link first."}), 400
    try:
        return jsonify(fetch_job(url))
    except FetchError as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        return jsonify({"error": "Something went wrong reading that page. Paste the description instead."}), 400


@app.route("/api/export", methods=["POST"])
def api_export():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    fmt = data.get("format", "pdf")
    template = data.get("template") if data.get("template") in TEMPLATES else "classic"
    preview = bool(data.get("preview"))
    if len(text) < 50:
        return jsonify({"error": "There's no tailored resume to download yet."}), 400
    if fmt == "docx" and not preview:
        blob = to_docx(text, template)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        fmt, blob, mime = "pdf", to_pdf(text, template), "application/pdf"
    return send_file(io.BytesIO(blob), mimetype=mime, as_attachment=not preview,
                     download_name=resume_filename(text, fmt))


if __name__ == "__main__":
    app.run(debug=True, port=5000)
