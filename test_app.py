import os
import tempfile
import unittest

from app import create_app


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, client, url, **data):
        client.get("/")
        with client.session_transaction() as s:
            data["csrf"] = s["csrf"]
        return client.post(url, data=data, follow_redirects=True)

    def login(self, email):
        client = self.app.test_client()
        self.post(client, "/login", email=email, password="password123")
        return client

    def test_full_flow(self):
        self.app.test_cli_runner().invoke(args=["create-admin", "--name", "Admin", "--email", "a@u.edu", "--password", "password123"])
        admin = self.login("a@u.edu")
        r = self.post(admin, "/events/new", title="Hackathon", description="Code", venue="Hall",
                      starts_at="2099-01-01T10:00", capacity="1")
        self.assertIn(b"Hackathon", r.data)
        for n, e in (("S1", "s1@u.edu"), ("S2", "s2@u.edu")):
            self.post(self.app.test_client(), "/register", name=n, email=e, password="password123")
        s1, s2 = self.login("s1@u.edu"), self.login("s2@u.edu")
        self.post(admin, "/events/1/invite", emails="s1@u.edu")
        self.assertIn(b"You are invited", s1.get("/").data)
        self.assertIn(b"You are registered", self.post(s1, "/events/1/register").data)
        self.assertIn(b"Event is full", self.post(s2, "/events/1/register").data)
        self.assertEqual(self.post(s1, "/events/1/feedback", rating="5").status_code, 403)
        self.assertEqual(self.post(s1, "/events/1/attendance", present="1").status_code, 403)
        self.post(admin, "/events/1/attendance", present="1")
        page = s1.get("/events/1").data.decode()
        code = page.split("/certificate/")[1].split('"')[0]
        self.assertIn(b"S1", s1.get(f"/certificate/{code}").data)
        self.assertIn(b"Thanks", self.post(s1, "/events/1/feedback", rating="5", comment="Great").data)
        self.assertIn(b"Great", admin.get("/events/1").data)
        self.assertEqual(admin.post("/events/1/delete").status_code, 400)


if __name__ == "__main__":
    unittest.main()
