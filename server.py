"""Sanghavi ERP interactive demo server. Standard library only.  Run: python3 server.py  (http://127.0.0.1:8080)"""
import json, os, sys, mimetypes, csv, io, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from app.db import AppError, connect, tx, DB_PATH
from app import api, seed, services as S, pdf as P

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8080"))


class H(BaseHTTPRequestHandler):
    server_version = "SanghaviDemo/1.0"

    def log_message(self, fmt, *a):
        if os.environ.get("QUIET") != "1": sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        self._api("GET", u.path[5:], q, None)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "Invalid JSON"})
        self._api("POST", u.path[5:], {}, body)

    def _static(self, path):
        if path in ("", "/") or not os.path.splitext(path)[1]: path = "/index.html"
        f = os.path.realpath(os.path.join(STATIC, path.lstrip("/")))
        if not f.startswith(STATIC) or not os.path.isfile(f): return self._send(404, b"Not found", "text/plain")
        with open(f, "rb") as fh: self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream")

    def _api(self, method, path, q, body):
        con = connect()
        try:
            if method == "POST" and path == "login":
                u = con.execute("SELECT username,name,role,token FROM users WHERE username=?", ((body or {}).get("username", ""),)).fetchone()
                if not u or not api.DEMO_MODE: raise AppError(401, "Unknown demo user")
                return self._send(200, dict(u))
            user = api.auth(con, self.headers)
            if method == "GET" and path.startswith("list/"):
                return self._send(200, api.list_resource(con, user, path[5:], q))
            if method == "GET" and path.startswith("export/"):
                name = path[7:]
                q = dict(q, size=5000, page=1)
                res = api.list_resource(con, user, name, q)
                buf = io.StringIO()
                applied = {k: v for k, v in q.items() if k not in ("size", "page", "token")}
                buf.write(f"# Sanghavi ERP demo export: {name}; filters: {json.dumps(applied)}; exported by {user['username']} at {S.now()}\n")
                if res["rows"]:
                    w = csv.DictWriter(buf, fieldnames=list(res["rows"][0].keys())); w.writeheader(); w.writerows(res["rows"])
                with tx(con): con.execute("INSERT INTO audit(ts,username,action,ref,detail) VALUES(datetime('now'),?,?,?,?)", (user["username"], "export", name, json.dumps(applied)))
                return self._send(200, buf.getvalue().encode(), "text/csv", {"Content-Disposition": f'attachment; filename="{name}.csv"'})
            if method == "GET" and path.startswith("pdf/"):
                kind = path[4:]
                if kind == "quote": api.need_perm(user, "view.sales"); data, name = P.quote_pdf(con, user, int(q["id"]))
                elif kind == "challan": api.need_perm(user, "dispatch", "view.ops"); data, name = P.challan_pdf(con, user, int(q["id"]))
                elif kind == "payslip": api.need_perm(user, "view.hr"); data, name = P.payslip_pdf(con, user, int(q["id"]), q.get("employee"))
                else: raise AppError(404, "Unknown document")
                return self._send(200, data, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"'})
            if method == "GET" and path in api.GET:
                perm, fn = api.GET[path]
                if perm: api.need_perm(user, *(perm if isinstance(perm, tuple) else (perm,)))
                return self._send(200, fn(con, user, q))
            if method == "POST" and path.startswith("master/"):
                parts = path.split("/")
                with tx(con):
                    if len(parts) == 3 and parts[2] in ("deactivate", "activate"):
                        return self._send(200, api.set_active(con, user, parts[1], int(body["id"]), parts[2] == "activate"))
                    return self._send(200, api.save_master(con, user, parts[1], body))
            if method == "POST" and path == "offline/replay":
                return self._send(200, api.offline_replay(con, user, body.get("items") or []))
            if method == "POST" and path == "admin/reset":
                api.need_perm(user, "admin")
                if not api.DEMO_MODE: raise AppError(403, "Reset exists only in demo mode")
                if body.get("confirm") != "RESET": raise AppError(422, "Type RESET to confirm", "confirm")
                con.close(); con = None
                seed.reset(DB_PATH)
                return self._send(200, {"ok": True, "message": "Demo data restored to the seeded state"})
            if method == "POST" and path in api.POST:
                perms, fn = api.POST[path]
                api.need_perm(user, *perms)
                key = body.pop("request_id", None) if path not in ("conv/reply",) else None
                if key:
                    prev = con.execute("SELECT result FROM idempotency WHERE key=?", ("api-" + key,)).fetchone()
                    if prev: return self._send(200, json.loads(prev[0]) | {"replayed": True} if isinstance(json.loads(prev[0]), dict) else json.loads(prev[0]))
                with tx(con):
                    res = fn(con, user, body)
                    if key: con.execute("INSERT INTO idempotency(key,result,ts) VALUES(?,?,?)", ("api-" + key, json.dumps(res, default=str), S.now()))
                if path in ("ship/confirm", "quote/send", "conv/reply", "campaign/run", "automation/run", "outbox/retry"):
                    with tx(con): S.dispatch_outbox(con)
                return self._send(200, res)
            raise AppError(404, "Unknown endpoint")
        except AppError as e:
            self._send(e.status, {"error": e.msg, "field": e.field})
        except (KeyError, ValueError, TypeError) as e:
            self._send(422, {"error": f"Missing or invalid input: {e}"})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": "Unexpected server error. The change was not saved."})
        finally:
            if con: con.close()


def main():
    if not os.path.exists(DB_PATH):
        print("No demo database yet, seeding…"); seed.reset(DB_PATH)
    print(f"Sanghavi ERP demo running at http://{HOST}:{PORT}  (demo mode: {'on' if api.DEMO_MODE else 'off'})")
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()


if __name__ == "__main__":
    main()
