import datetime
import hmac
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


ROOT = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.join(ROOT, 'Gemini_Feedback_Project')
DEFAULT_HTML = os.path.join(ROOT, 'project_gemini.html')
DATA_FILE = os.environ.get('GEMINI_DATA_FILE', os.path.join(ROOT, 'feedback.json'))
ADMIN_PASSWORD = os.environ.get('GEMINI_ADMIN_PASSWORD', '')
SESSION_COOKIE = 'gemini_admin_session'
SESSION_LIFETIME = 8 * 60 * 60
MAX_REQUEST_SIZE = 64 * 1024
DATA_LOCK = threading.Lock()
SESSIONS = {}
LOGIN_ATTEMPTS = {}
LOGIN_LOCK = threading.Lock()
STATIC_FILES = {
    '/admin.html': 'admin_gemini.html',
    '/admin_gemini.html': 'admin_gemini.html',
    '/project_gemini.html': 'project_gemini.html',
    '/style_gemini.css': 'style_gemini.css',
    '/script_gemini.js': 'script_gemini.js',
}


def load_feedback():
    if not os.path.exists(DATA_FILE):
        return []
    with open(DATA_FILE, 'r', encoding='utf-8') as file:
        feedback = json.load(file)
    if not isinstance(feedback, list):
        raise ValueError('Feedback data must be a list.')
    return feedback


def save_feedback(feedback):
    temporary_path = DATA_FILE + '.tmp'
    with open(temporary_path, 'w', encoding='utf-8') as file:
        json.dump(feedback, file, ensure_ascii=False, indent=2)
    os.replace(temporary_path, DATA_FILE)


def validate_feedback(data):
    if not isinstance(data, dict):
        raise ValueError('Invalid submission.')

    name = str(data.get('name', '')).strip()
    email = str(data.get('email', '')).strip()
    message = str(data.get('message', '')).strip()
    use_case = str(data.get('useCase', '')).strip()
    rating = data.get('rating')
    features = data.get('features', [])

    try:
        rating = int(rating)
    except (TypeError, ValueError):
        raise ValueError('Choose a rating from 1 to 5.') from None

    if not name or len(name) > 120:
        raise ValueError('Name is required and must be 120 characters or fewer.')
    if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        raise ValueError('Enter a valid email address.')
    if not message or len(message) > 5000:
        raise ValueError('Feedback is required and must be 5000 characters or fewer.')
    if not use_case or len(use_case) > 120:
        raise ValueError('Choose a valid use case.')
    if rating not in range(1, 6):
        raise ValueError('Choose a rating from 1 to 5.')
    if not isinstance(features, list):
        raise ValueError('Invalid feature selection.')

    allowed_features = {'Accuracy', 'Speed', 'Creativity', 'Ease of use'}
    if any(not isinstance(feature, str) or feature not in allowed_features for feature in features):
        raise ValueError('Invalid feature selection.')

    return {
        'name': name,
        'email': email,
        'rating': rating,
        'useCase': use_case,
        'features': features,
        'message': message,
        'submittedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


class FeedbackHandler(BaseHTTPRequestHandler):
    def get_file_for_request(self):
        request_path = urlsplit(self.path).path
        if request_path in ('', '/', '/index.html', '/project.html', '/project1.html'):
            return DEFAULT_HTML
        filename = STATIC_FILES.get(request_path)
        if not filename:
            return None
        root_file = os.path.join(ROOT, filename)
        project_file = os.path.join(PROJECT_DIR, filename)
        return root_file if os.path.isfile(root_file) else project_file

    def send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        if extra_headers:
            for name, value in extra_headers:
                self.send_header(name, value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            content_length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise ValueError('Invalid request size.') from None
        if content_length < 1 or content_length > MAX_REQUEST_SIZE:
            raise ValueError('Invalid request size.')
        try:
            data = json.loads(self.rfile.read(content_length).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError('Invalid JSON request.') from None
        if not isinstance(data, dict):
            raise ValueError('Invalid request.')
        return data

    def get_session_token(self):
        cookie_header = self.headers.get('Cookie', '')
        for cookie in cookie_header.split(';'):
            name, separator, value = cookie.strip().partition('=')
            if separator and name == SESSION_COOKIE:
                return value
        return ''

    def is_admin_authenticated(self):
        token = self.get_session_token()
        if not token:
            return False
        with LOGIN_LOCK:
            expires_at = SESSIONS.get(token)
            if expires_at is None:
                return False
            if expires_at <= time.time():
                del SESSIONS[token]
                return False
            return True

    def require_admin(self):
        if self.is_admin_authenticated():
            return True
        self.send_json(401, {'error': 'Admin login required.'})
        return False

    def is_login_rate_limited(self):
        now = time.time()
        client = self.client_address[0]
        with LOGIN_LOCK:
            attempts = [attempt for attempt in LOGIN_ATTEMPTS.get(client, []) if now - attempt < 900]
            LOGIN_ATTEMPTS[client] = attempts
            return len(attempts) >= 5

    def record_failed_login(self):
        client = self.client_address[0]
        with LOGIN_LOCK:
            LOGIN_ATTEMPTS.setdefault(client, []).append(time.time())

    def do_GET(self):
        request_path = urlsplit(self.path).path
        if request_path == '/api/feedback':
            if not self.require_admin():
                return
            try:
                with DATA_LOCK:
                    feedback = load_feedback()
            except (OSError, json.JSONDecodeError, ValueError):
                self.send_json(500, {'error': 'Could not load feedback.'})
                return
            self.send_json(200, {'feedback': feedback})
            return

        if request_path == '/api/admin/session':
            self.send_json(200, {'authenticated': self.is_admin_authenticated()})
            return

        file_path = self.get_file_for_request()
        if not file_path:
            self.send_response(404)
            self.end_headers()
            return

        content_type = 'text/html; charset=utf-8'
        if file_path.endswith('.css'):
            content_type = 'text/css; charset=utf-8'
        elif file_path.endswith('.js'):
            content_type = 'application/javascript; charset=utf-8'

        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        with open(file_path, 'r', encoding='utf-8') as file:
            self.wfile.write(file.read().encode('utf-8'))

    def do_POST(self):
        request_path = urlsplit(self.path).path
        if request_path == '/api/login':
            if not ADMIN_PASSWORD:
                self.send_json(503, {'error': 'Admin login is not configured on the server.'})
                return
            if self.is_login_rate_limited():
                self.send_json(429, {'error': 'Too many login attempts. Try again in 15 minutes.'})
                return
            try:
                password = self.read_json().get('password', '')
            except ValueError as error:
                self.send_json(400, {'error': str(error)})
                return
            if not isinstance(password, str) or not hmac.compare_digest(password, ADMIN_PASSWORD):
                self.record_failed_login()
                self.send_json(401, {'error': 'Incorrect admin password.'})
                return

            token = secrets.token_urlsafe(32)
            with LOGIN_LOCK:
                SESSIONS[token] = time.time() + SESSION_LIFETIME
                LOGIN_ATTEMPTS.pop(self.client_address[0], None)
            cookie = f'{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_LIFETIME}'
            if self.headers.get('X-Forwarded-Proto', '').lower() == 'https':
                cookie += '; Secure'
            self.send_json(200, {'authenticated': True}, [('Set-Cookie', cookie)])
            return

        if request_path == '/api/logout':
            token = self.get_session_token()
            with LOGIN_LOCK:
                SESSIONS.pop(token, None)
            cookie = f'{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'
            if self.headers.get('X-Forwarded-Proto', '').lower() == 'https':
                cookie += '; Secure'
            self.send_json(200, {'authenticated': False}, [('Set-Cookie', cookie)])
            return

        if request_path != '/api/feedback':
            self.send_response(404)
            self.end_headers()
            return

        try:
            entry = validate_feedback(self.read_json())
        except ValueError as error:
            self.send_json(400, {'error': str(error)})
            return

        try:
            with DATA_LOCK:
                feedback = load_feedback()
                feedback.insert(0, entry)
                save_feedback(feedback)
        except (OSError, json.JSONDecodeError, ValueError):
            self.send_json(500, {'error': 'Could not save feedback. Please try again.'})
            return
        self.send_json(201, {'message': 'Feedback submitted successfully.'})

    def do_DELETE(self):
        if urlsplit(self.path).path != '/api/feedback':
            self.send_response(404)
            self.end_headers()
            return
        if not self.require_admin():
            return
        try:
            with DATA_LOCK:
                save_feedback([])
        except OSError:
            self.send_json(500, {'error': 'Could not clear feedback.'})
            return
        self.send_json(200, {'message': 'All feedback was deleted.'})

    def log_message(self, format, *args):
        return


if __name__ == '__main__':
    if len(ADMIN_PASSWORD) < 12:
        raise SystemExit(
            'Set GEMINI_ADMIN_PASSWORD to a unique password of at least 12 characters before starting the server.'
        )
    port = int(os.environ.get('PORT', '8000'))
    server = ThreadingHTTPServer(('0.0.0.0', port), FeedbackHandler)
    print(f'Server listening on port {port} on all network interfaces.')
    print(f'On this computer: http://127.0.0.1:{port}/project_gemini.html')
    server.serve_forever()