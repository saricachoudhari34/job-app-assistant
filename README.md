# AI Job Application Assistant

Resume/JD matching + ATS scoring + AI tailoring. Pure-Python matching and exports
(no numpy/scikit-learn, no extra packages for PDF/DOCX), so it works on 32-bit Python.

## Features
- Paste a job link to fetch the job description (or paste it yourself)
- Job match score and ATS score (keywords + format checks)
- AI-tailored, ATS-friendly resume with before/after scores and honest "gaps"
- Edit the tailored resume, re-check its score, download as PDF or DOCX
- 6 ATS-safe templates (Classic, Jake's, Modern Blue, Campus Fresher, Executive, Minimal Teal) with live preview

## Setup (PowerShell)
    python -m venv venv
    .\venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    copy .env.example .env      # first time only: add GEMINI_API_KEY for AI tailoring
    python app.py

Open https://job-app-assistant-xz9h.onrender.com
