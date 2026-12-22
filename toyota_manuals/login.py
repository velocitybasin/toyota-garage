"""Log in to TIS: tis-clone's tis-login.sh in Python, split into the steps the login window shows.

    s = LoginSession()
    s.start(username, password)   -> ["Email: j***@...", "SMS: ***-1234"]  (or [] if TIS asks for no code)
    s.choose(0)                   TIS sends the code by the chosen method
    s.finish(code)                checks the session can download a subscriber-only page, saves the cookies

Toyota's OpenAM REST API answers each step with a JSON list of callbacks; we fill in the inputs and post it back.
"""

import json
import os
import time

import requests

OPENAM_AUTH_URL = os.environ.get("TM_OPENAM_URL") or (
    "https://ep.fram.idm.toyota.com/openam/json/realms/root/realms/dealerdaily/authenticate"
    "?authIndexType=service&authIndexValue=Techinfo")
WEBSITE = os.environ.get("TM_TIS_URL") or "https://techinfo.toyota.com"    # TM_*: for testing against a fake TIS
PORTAL_URL = WEBSITE + "/t3Portal/login"
TESTPAGE = "/t3Portal/staticcontent/en/techinfo/docs/glossary.pdf"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"


class LoginError(Exception):
    pass


def portal_problem():
    """None if TIS answers at all, else what's wrong (so no 2FA code is wasted while it's down)"""
    try:
        r = requests.get(WEBSITE + "/t3Portal/", timeout=(20, 60), allow_redirects=False,
                         headers={"User-Agent": USER_AGENT})
    except requests.RequestException as e:
        return "can't reach TIS (%s)" % type(e).__name__
    return "TIS answered HTTP %d" % r.status_code if r.status_code >= 500 else None


class LoginSession:
    def __init__(self, cookie_file):
        self.cookie_file = cookie_file
        self.http = requests.Session()
        self.http.headers["User-Agent"] = USER_AGENT
        self.state = None

    def _post(self, payload):
        try:
            r = self.http.post(OPENAM_AUTH_URL, data=json.dumps(payload), timeout=(20, 60), headers={
                "Content-Type": "application/json", "Accept-API-Version": "resource=2.1"})
        except requests.RequestException as e:
            raise LoginError("Couldn't reach Toyota's login server (%s).  Check the internet connection." % type(e).__name__)
        try:
            data = r.json()
        except ValueError:
            raise LoginError("Toyota's login server sent an unexpected answer (HTTP %d)." % r.status_code)
        if r.status_code == 401 or ("tokenId" not in data and "callbacks" not in data):
            msg = data.get("message") or data.get("reason") or "HTTP %d" % r.status_code
            raise LoginError("TIS didn't accept that: %s" % msg)
        return data

    def start(self, username, password):
        """Send the username and password.  Returns the 2FA choices TIS offers"""
        problem = portal_problem()
        if problem:
            raise LoginError("TIS isn't answering right now (%s), so no code was sent.  Try again in a few minutes." % problem)
        data = self._post({})
        if "callbacks" not in data:
            raise LoginError("Toyota's login server sent an unexpected answer.")
        for cb in data["callbacks"]:
            if cb.get("type") == "NameCallback":
                cb["input"][0]["value"] = username
            elif cb.get("type") == "PasswordCallback":
                cb["input"][0]["value"] = password
        data = self._post(data)
        self.state = data
        if "tokenId" in data:
            return []
        cbs = data.get("callbacks", [])
        if cbs and cbs[0].get("type") == "ChoiceCallback":
            return list(cbs[0]["output"][1]["value"])
        if cbs and cbs[0].get("type") in ("NameCallback", "PasswordCallback"):
            raise LoginError("TIS didn't accept the username or password.")
        return None             # already at the code step

    def choose(self, index):
        """Ask TIS to send the code by choice index (0 is usually email, 1 text)"""
        data = self.state
        data["callbacks"][0]["input"][0]["value"] = int(index)
        self.state = self._post(data)

    def finish(self, code):
        """Send the code, open the TIS portal session and save its cookies.  Raises LoginError"""
        data = self.state
        if "tokenId" not in data:
            cbs = data.get("callbacks") or []
            if not cbs:
                raise LoginError("TIS sent nothing to type the code into.  Start the login again.")
            cbs[0]["input"][0]["value"] = code.strip()
            data = self._post(data)
            if "tokenId" not in data:
                raise LoginError("TIS didn't accept that code.  Check it, or start again for a new one.")
        token = data["tokenId"]
        jar = self.http.cookies
        for domain in ("ep.fram.idm.toyota.com", "techinfo.toyota.com"):
            jar.set("iPlanetDirectoryPro", token, domain=domain, path="/", secure=True)
        try:
            self.http.get(PORTAL_URL, timeout=(20, 120), headers={"Referer": WEBSITE + "/"})
        except requests.RequestException as e:
            raise LoginError("Couldn't open the TIS portal (%s).  Try again." % type(e).__name__)
        if not any(c.name.upper() == "T3SESSIONID" for c in jar):
            raise LoginError("TIS logged you in but didn't open a session.  It may be busy; try again in a few minutes.")
        # The portal page itself often answers 403 although the session works, so test a subscriber-only PDF
        for attempt in range(3):
            try:
                r = self.http.get(WEBSITE + TESTPAGE, timeout=(20, 60))
                if r.content.startswith(b"%PDF"):
                    self.save()
                    return True
            except requests.RequestException:
                pass
            if attempt < 2:
                time.sleep(10)
        raise LoginError("TIS logged you in, but the session can't open manuals.  Is the subscription active?  "
                         "TIS also does this if the account is logged in somewhere else.")

    def save(self):
        """Netscape cookie file, as tis-fetch.py reads it"""
        lines = ["# Netscape HTTP Cookie File\n"]
        for c in self.http.cookies:
            lines.append("\t".join([c.domain, "TRUE" if c.domain.startswith(".") else "FALSE", c.path,
                                    "TRUE" if c.secure else "FALSE", str(c.expires or 0), c.name,
                                    c.value or ""]) + "\n")
        os.makedirs(os.path.dirname(self.cookie_file), exist_ok=True)
        tmp = self.cookie_file + ".tmp"
        with open(tmp, "w") as fh:
            fh.writelines(lines)
        os.replace(tmp, self.cookie_file)
