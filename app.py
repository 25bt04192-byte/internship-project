import os
import secrets
import sqlite3
from datetime import datetime, timedelta
from functools import wraps

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student');
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
  venue TEXT NOT NULL, starts_at TEXT NOT NULL, capacity INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS registrations(
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  attended INTEGER NOT NULL DEFAULT 0, certificate_code TEXT UNIQUE,
  UNIQUE(event_id, user_id));
CREATE TABLE IF NOT EXISTS invitations(
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  email TEXT NOT NULL, UNIQUE(event_id, email));
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5), comment TEXT NOT NULL,
  UNIQUE(event_id, user_id));
"""


def secret_key():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(BASE, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read()


def create_app(database=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secret_key(),
                      DATABASE=database or os.path.join(BASE, "events.db"),
                      SESSION_COOKIE_SAMESITE="Lax")

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    def one(sql, *args):
        return db().execute(sql, args).fetchone()

    def many(sql, *args):
        return db().execute(sql, args).fetchall()

    def run(sql, *args):
        cur = db().execute(sql, args)
        db().commit()
        return cur

    @app.teardown_appcontext
    def close(_):
        if "db" in g:
            g.db.close()

    with app.app_context():
        db().executescript(SCHEMA)

    @app.before_request
    def load_user():
        uid = session.get("user_id")
        g.user = one("SELECT * FROM users WHERE id=?", uid) if uid else None
        if request.method == "POST":
            token = session.get("csrf")
            if not token or not secrets.compare_digest(token.encode(), request.form.get("csrf", "").encode()):
                abort(400)

    @app.context_processor
    def inject():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return {"csrf": session["csrf"], "user": g.get("user")}

    @app.template_filter("when")
    def when(value):
        return datetime.fromisoformat(value).strftime("%d %b %Y, %I:%M %p")

    def login_required(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if not g.user:
                flash("Please log in first.")
                return redirect(url_for("login"))
            return view(*a, **kw)
        return wrapped

    def admin_required(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if g.user["role"] != "admin":
                abort(403)
            return view(*a, **kw)
        return wrapped

    def get_event(event_id):
        return one("SELECT * FROM events WHERE id=?", event_id) or abort(404)

    def started(event):
        return datetime.fromisoformat(event["starts_at"]) <= datetime.now()

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            if not name or "@" not in email or len(password) < 8:
                flash("Enter a name, a valid email and a password of 8+ characters.")
            elif one("SELECT 1 FROM users WHERE email=?", email):
                flash("That email is already registered.")
            else:
                run("INSERT INTO users(name,email,password) VALUES(?,?,?)",
                    name, email, generate_password_hash(password))
                flash("Account created. Please log in.")
                return redirect(url_for("login"))
        return render_template("auth.html", mode="register")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = one("SELECT * FROM users WHERE email=?", request.form.get("email", "").strip().lower())
            if user and check_password_hash(user["password"], request.form.get("password", "")):
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("index"))
            flash("Wrong email or password.")
        return render_template("auth.html", mode="login")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/")
    def index():
        events = many("""SELECT e.*, COUNT(r.id) AS taken FROM events e
                         LEFT JOIN registrations r ON r.event_id=e.id
                         GROUP BY e.id ORDER BY e.starts_at""")
        invites, mine = [], []
        if g.user:
            invites = many("""SELECT e.* FROM invitations i JOIN events e ON e.id=i.event_id
                              WHERE i.email=?""", g.user["email"])
            mine = many("""SELECT e.*, r.attended, r.certificate_code FROM registrations r
                           JOIN events e ON e.id=r.event_id WHERE r.user_id=?""", g.user["id"])
        return render_template("index.html", events=events, invites=invites, mine=mine)

    def save_event(event_id=None):
        f = request.form
        try:
            values = [f["title"].strip(), f["description"].strip(), f["venue"].strip(),
                      datetime.fromisoformat(f["starts_at"]).isoformat(timespec="minutes"),
                      int(f["capacity"])]
            if not all(values) or values[4] < 1:
                raise ValueError
        except (KeyError, ValueError):
            flash("Fill in every field. Capacity must be at least 1.")
            return None
        if event_id:
            run("UPDATE events SET title=?,description=?,venue=?,starts_at=?,capacity=? WHERE id=?",
                *values, event_id)
            return event_id
        return run("INSERT INTO events(title,description,venue,starts_at,capacity) VALUES(?,?,?,?,?)",
                   *values).lastrowid

    @app.route("/events/new", methods=["GET", "POST"])
    @admin_required
    def new_event():
        if request.method == "POST" and (event_id := save_event()):
            return redirect(url_for("event", event_id=event_id))
        return render_template("event_form.html", event=None)

    @app.route("/events/<int:event_id>/edit", methods=["GET", "POST"])
    @admin_required
    def edit_event(event_id):
        event = get_event(event_id)
        if request.method == "POST" and save_event(event_id):
            return redirect(url_for("event", event_id=event_id))
        return render_template("event_form.html", event=event)

    @app.post("/events/<int:event_id>/delete")
    @admin_required
    def delete_event(event_id):
        run("DELETE FROM events WHERE id=?", event_id)
        return redirect(url_for("index"))

    @app.route("/events/<int:event_id>")
    def event(event_id):
        ev = get_event(event_id)
        taken = one("SELECT COUNT(*) FROM registrations WHERE event_id=?", event_id)[0]
        reg = feedback = None
        attendees, invites, reviews = [], [], []
        if g.user:
            reg = one("SELECT * FROM registrations WHERE event_id=? AND user_id=?", event_id, g.user["id"])
            feedback = one("SELECT * FROM feedback WHERE event_id=? AND user_id=?", event_id, g.user["id"])
            if g.user["role"] == "admin":
                attendees = many("""SELECT r.*, u.name, u.email FROM registrations r
                                    JOIN users u ON u.id=r.user_id WHERE r.event_id=? ORDER BY u.name""", event_id)
                invites = many("SELECT * FROM invitations WHERE event_id=?", event_id)
                reviews = many("""SELECT f.*, u.name FROM feedback f JOIN users u ON u.id=f.user_id
                                  WHERE f.event_id=?""", event_id)
        return render_template("event.html", event=ev, taken=taken, reg=reg, feedback=feedback,
                               attendees=attendees, invites=invites, reviews=reviews, started=started(ev))

    @app.post("/events/<int:event_id>/register")
    @login_required
    def join(event_id):
        ev = get_event(event_id)
        if started(ev):
            flash("Registration is closed.")
        else:
            # One statement, so two people cannot both take the last seat.
            cur = run("""INSERT OR IGNORE INTO registrations(event_id,user_id)
                         SELECT ?,? WHERE (SELECT COUNT(*) FROM registrations WHERE event_id=?) < ?""",
                      event_id, g.user["id"], event_id, ev["capacity"])
            flash("You are registered." if cur.rowcount else "Event is full or you already registered.")
        return redirect(url_for("event", event_id=event_id))

    @app.post("/events/<int:event_id>/invite")
    @admin_required
    def invite(event_id):
        get_event(event_id)
        emails = request.form.get("emails", "").replace(",", " ").split()
        for email in emails:
            if "@" in email:
                run("INSERT OR IGNORE INTO invitations(event_id,email) VALUES(?,?)", event_id, email.lower())
        flash("Invitations saved. Invitees see them on their home page.")
        return redirect(url_for("event", event_id=event_id))

    @app.post("/events/<int:event_id>/attendance")
    @admin_required
    def attendance(event_id):
        get_event(event_id)
        present = set(request.form.getlist("present"))
        for r in many("SELECT * FROM registrations WHERE event_id=?", event_id):
            here = str(r["id"]) in present
            code = (r["certificate_code"] or secrets.token_hex(8)) if here else None
            run("UPDATE registrations SET attended=?, certificate_code=? WHERE id=?", int(here), code, r["id"])
        flash("Attendance saved.")
        return redirect(url_for("event", event_id=event_id))

    @app.post("/events/<int:event_id>/feedback")
    @login_required
    def give_feedback(event_id):
        get_event(event_id)
        if not one("SELECT 1 FROM registrations WHERE event_id=? AND user_id=? AND attended=1",
                   event_id, g.user["id"]):
            abort(403)
        rating = request.form.get("rating", type=int)
        if rating not in range(1, 6):
            abort(400)
        run("INSERT OR REPLACE INTO feedback(event_id,user_id,rating,comment) VALUES(?,?,?,?)",
            event_id, g.user["id"], rating, request.form.get("comment", "").strip())
        flash("Thanks for your feedback.")
        return redirect(url_for("event", event_id=event_id))

    @app.route("/certificate/<code>")
    def certificate(code):
        cert = one("""SELECT u.name, e.title, e.venue, e.starts_at, r.certificate_code AS code
                      FROM registrations r JOIN users u ON u.id=r.user_id
                      JOIN events e ON e.id=r.event_id WHERE r.certificate_code=?""", code) or abort(404)
        return render_template("certificate.html", cert=cert)

    @app.cli.command("create-admin")
    @click.option("--name", prompt=True)
    @click.option("--email", prompt=True)
    @click.password_option()
    def create_admin(name, email, password):
        run("""INSERT INTO users(name,email,password,role) VALUES(?,?,?,'admin')
               ON CONFLICT(email) DO UPDATE SET role='admin', password=excluded.password""",
            name, email.strip().lower(), generate_password_hash(password))
        click.echo("Admin ready.")

    @app.cli.command("setup")
    @click.pass_context
    def setup(ctx):
        """Add sample events and create the first admin, only if missing."""
        if not one("SELECT 1 FROM events"):
            for days, title, venue, seats in ((7, "Tech Fest", "Main Auditorium", 200),
                                              (14, "Coding Hackathon", "Computer Lab 1", 60),
                                              (21, "Career Guidance Seminar", "Seminar Hall", 100)):
                start = (datetime.now() + timedelta(days=days)).replace(hour=10, minute=0)
                run("INSERT INTO events(title,description,venue,starts_at,capacity) VALUES(?,?,?,?,?)",
                    title, "Sample event. Edit or delete it.", venue,
                    start.isoformat(timespec="minutes"), seats)
        if not one("SELECT 1 FROM users WHERE role='admin'"):
            click.echo("Create your admin account (password of 8+ characters, hidden while typing).")
            ctx.invoke(create_admin, **{k: click.prompt(k.title(), hide_input=k == "password",
                                        confirmation_prompt=k == "password")
                                        for k in ("name", "email", "password")})

    return app


app = create_app()

if __name__ == "__main__":
    app.run()
