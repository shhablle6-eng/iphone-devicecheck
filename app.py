import os
import hmac
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from flask import Flask, request, jsonify, render_template_string, session, redirect, url_for, abort

APP_SECRET = os.environ.get("APP_SECRET", "change-this-secret-before-deploying")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "change-this-admin-password")
DB_PATH = os.environ.get("DB_PATH", "devices.sqlite3")

app = Flask(__name__)
app.secret_key = APP_SECRET
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

LANDING = r"""
<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>فحص معلومات iPhone بموافقتك</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#08090d;color:#f5f5f7;font-family:Arial,sans-serif;min-height:100vh;display:grid;place-items:center;padding:20px}
.card{width:min(100%,440px);background:#14151c;border:1px solid #30313b;border-radius:22px;padding:28px;box-shadow:0 20px 70px #0008}
.brand{font-weight:800;font-size:25px;letter-spacing:-1px}.brand span{color:#ff477e}
p{color:#b8bac6;line-height:1.8}.tag{display:inline-block;color:#7de4c0;border:1px solid #286b59;border-radius:20px;padding:6px 11px;font-size:12px;margin:16px 0}
button{width:100%;border:0;border-radius:12px;padding:15px;background:linear-gradient(90deg,#ff477e,#8c5cff);color:white;font-size:16px;font-weight:700;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}.fine{font-size:12px;color:#8f92a2}.result{margin-top:15px;white-space:pre-wrap;color:#a8f0d6}
</style></head><body><main class="card">
<div class="brand">Device<span>Check</span> 🍎</div>
<div class="tag">فحص واضح وبموافقتك</div>
<h2>تحقق من معلومات جهاز iPhone</h2>
<p>هذه صفحة فحص مستقلة وليست تابعة إلى TikTok أو Apple. بعد موافقتك، سترسل معلومات تقنية أساسية عن المتصفح والشاشة واللغة والمنطقة الزمنية إلى لوحة الفحص.</p>
<p class="fine">لن نطلب كلمة مرورك، ولن نصل إلى الصور أو الملفات أو الرسائل أو جهات الاتصال أو موقع GPS.</p>
<button id="go" onclick="sendInfo()">أوافق وأبدأ الفحص</button>
<div id="out" class="result" role="status"></div>
</main>
<script>
async function sendInfo(){
 const out=document.getElementById('out'),btn=document.getElementById('go');
 if(!/iPhone/i.test(navigator.userAgent)){out.textContent='هذه التجربة مخصصة لمتصفح iPhone فقط.';return;}
 btn.disabled=true;out.textContent='جارٍ إرسال المعلومات التي وافقت عليها...';
 const payload={
   device:'iPhone',
   userAgent:navigator.userAgent.slice(0,500),
   platform:String(navigator.platform||'').slice(0,100),
   language:String(navigator.language||'').slice(0,30),
   screen:screen.width+'x'+screen.height,
   timezone:Intl.DateTimeFormat().resolvedOptions().timeZone
 };
 try{
   const r=await fetch('/api/consent',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
   const j=await r.json();
   out.textContent=r.ok?'تم الفحص بنجاح. شكراً لموافقتك.':'تعذر إكمال الفحص: '+(j.error||'خطأ غير معروف');
 }catch(e){out.textContent='تعذر الاتصال بالخادم.';}
 btn.disabled=false;
}
</script></body></html>
"""

LOGIN = r"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>دخول لوحة الإدارة</title><style>body{background:#090a10;color:#eee;font-family:Arial;display:grid;place-items:center;height:100vh;margin:0}.box{background:#171923;padding:28px;border-radius:16px;width:min(90%,360px)}input,button{width:100%;padding:13px;margin-top:12px;border-radius:9px;border:1px solid #444;background:#222;color:white}button{background:#8c5cff;border:0}</style>
<div class="box"><h2>لوحة DeviceCheck</h2><form method="post"><label>كلمة مرور الإدارة</label><input name="password" type="password" required><button>دخول</button></form></div></html>"""

DASH = r"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>لوحة النتائج</title><style>
body{background:#090a10;color:#eee;font-family:Arial;margin:0;padding:24px}h1{font-size:24px}.muted{color:#aaa}.wrap{overflow:auto;background:#151722;border-radius:14px;padding:14px}table{border-collapse:collapse;width:100%;min-width:760px}td,th{padding:12px;border-bottom:1px solid #303341;text-align:right;vertical-align:top}th{color:#a9a0ff}code{white-space:pre-wrap;word-break:break-word;color:#b8f0dc}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}a{color:#b7a5ff}
</style><div class="top"><h1>نتائج الفحص — {{ rows|length }} جهاز</h1><a href="/admin/logout">تسجيل الخروج</a></div>
<p class="muted">تظهر هنا فقط البيانات التقنية التي أرسلها المستخدم بعد الضغط على زر الموافقة.</p>
<div class="wrap"><table><thead><tr><th>التاريخ (UTC)</th><th>الجهاز</th><th>النظام/المتصفح</th><th>اللغة</th><th>الشاشة</th><th>المنطقة الزمنية</th></tr></thead><tbody>
{% for r in rows %}<tr><td>{{r["created_at"]}}</td><td>{{r["device"]}}</td><td><code>{{r["user_agent"]}}</code></td><td>{{r["language"]}}</td><td>{{r["screen"]}}</td><td>{{r["timezone"]}}</td></tr>{% else %}<tr><td colspan="6">لا توجد نتائج حتى الآن.</td></tr>{% endfor %}
</tbody></table></div></html>"""

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS scans(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL, device TEXT NOT NULL,
            user_agent TEXT, platform TEXT, language TEXT,
            screen TEXT, timezone TEXT
        )""")

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

@app.get("/")
def home():
    return render_template_string(LANDING)

@app.post("/api/consent")
def consent():
    data = request.get_json(silent=True) or {}
    if data.get("device") != "iPhone":
        return jsonify(error="هذا الفحص مخصص للآيفون فقط."), 400

    def clean(key, limit=500):
        value = data.get(key, "")
        return str(value)[:limit] if isinstance(value, (str, int, float)) else ""

    user_agent = clean("userAgent")
    if "iPhone" not in user_agent:
        return jsonify(error="لم يتم التحقق من متصفح iPhone."), 400

    with db() as con:
        con.execute("""INSERT INTO scans(created_at,device,user_agent,platform,language,screen,timezone)
            VALUES(?,?,?,?,?,?,?)""", (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "iPhone", user_agent, clean("platform",100), clean("language",30),
            clean("screen",30), clean("timezone",100)
        ))
    return jsonify(status="ok")

@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        supplied = request.form.get("password", "")
        if hmac.compare_digest(supplied, ADMIN_PASSWORD):
            session["admin"] = True
            return redirect(url_for("dashboard"))
        return "كلمة المرور غير صحيحة", 401
    return render_template_string(LOGIN)

@app.get("/admin")
@admin_required
def dashboard():
    with db() as con:
        rows = con.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 500").fetchall()
    return render_template_string(DASH, rows=rows)

@app.get("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/health")
def health():
    return jsonify(status="ok")

if __name__ == "__main__":
    init_db()
    # Local development only. Use a production WSGI server and HTTPS when hosted.
    app.run(host="127.0.0.1", port=5000, debug=False)
