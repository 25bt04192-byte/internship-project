# University Event Management System

Events, registrations, invitations, attendance, certificates and feedback. Flask + SQLite.

## Simple HTML version

Double-click `index.html`. Data stays in that browser and the login is for demo only.

## Run

Windows: install Python, then double-click `start.bat`.

Or by hand:

    python -m venv .venv
    .venv\Scripts\activate        # Windows
    source .venv/bin/activate     # Mac / Linux
    pip install -r requirements.txt
    flask --app app create-admin
    flask --app app run

Open http://127.0.0.1:5000

## Use

1. Log in as admin and create an event.
2. Students sign up and register.
3. Admin invites people, then marks attendance.
4. Students who attended get a certificate and can leave feedback.

Invitations appear inside the website. No email is sent.

## Test

    python test_app.py
