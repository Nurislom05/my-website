import sqlite3
from datetime import datetime, timedelta, date
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
# ВАЖНО: Замените 'your_secret_key_here' на сложный ключ!
app.secret_key = 'your_secret_key_here' 
DATABASE = 'time_tracker.db'

# --- База данных ---
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row 
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                last_login TEXT,
                hourly_rate REAL DEFAULT 0.0,
                calculation_mode TEXT DEFAULT 'actual'
            )
        ''')
        db.execute('''
            CREATE TABLE IF NOT EXISTS shifts (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                start_time TEXT,
                end_time TEXT,
                duration REAL,
                is_day_off INTEGER DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')
        db.commit()

        # Создание тестового пользователя nr05 (если не существует)
        cursor = db.execute("SELECT id FROM users WHERE username = 'nr05'")
        if cursor.fetchone() is None:
            db.execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", 
                       ('nr05', generate_password_hash('nr0512'), 'user'))
            db.commit()
        # Создание админ пользователя (если не существует)
        cursor = db.execute("SELECT id FROM users WHERE username = 'nr0510'")
        if cursor.fetchone() is None:
            db.execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", 
                       ('nr0510', generate_password_hash('nr05'), 'admin'))
            db.commit()

# --- Хелперы ---
def login_required(f):
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

def admin_required(f):
    def wrapper(*args, **kwargs):
        if 'role' not in session or session['role'] != 'admin':
            return redirect(url_for('user_dashboard'))
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

def calculate_duration(start_time_str, end_time_str):
    if not start_time_str or not end_time_str:
        return 0.0
    
    start = datetime.strptime(start_time_str, '%H:%M')
    end = datetime.strptime(end_time_str, '%H:%M')
    
    if end <= start:
        end += timedelta(days=1)
        
    duration = (end - start).total_seconds() / 3600
    return round(duration, 2)

# --- ИЗМЕНЕНА ФУНКЦИЯ: Проверка, можно ли редактировать эту неделю ---
def is_shift_date_editable(date_str):
    try:
        shift_date = datetime.strptime(date_str, '%Y-%m-%d')
    except ValueError:
        return False # Неверный формат даты

    # Текущее время (с точностью до секунды)
    now = datetime.now()
    
    # 1. Находим начало недели, к которой относится дата (Понедельник 00:00)
    start_of_shift_week = shift_date - timedelta(days=shift_date.weekday())
    
    # 2. Находим время закрытия: 00:00 следующего понедельника
    closing_time = start_of_shift_week + timedelta(days=7)

    # Разрешено редактировать, если текущее время МЕНЬШЕ, чем время закрытия.
    # Если now >= closing_time, то неделя закрыта.
    return now < closing_time
# ------------------------------------------------------------------------

# --- Статистика и расчет зарплаты (Остаются прежними) ---
def get_user_stats(user_id, month=None, year=None):
    db = get_db()
    
    user = db.execute("SELECT hourly_rate, calculation_mode FROM users WHERE id = ?", (user_id,)).fetchone()
    rate = user['hourly_rate'] if user else 0.0
    mode = user['calculation_mode'] if user else 'actual'
    
    if not month or not year:
        now = datetime.now()
        year = now.year
        month = now.month
    
    date_prefix = f"{year}-{str(month).zfill(2)}"
    
    shifts = db.execute("SELECT * FROM shifts WHERE user_id = ? AND date LIKE ?", 
                         (user_id, date_prefix + '%')).fetchall()
    
    total_hours = 0.0
    total_shifts = 0 
    total_day_off_count = 0 
    
    for shift in shifts:
        if shift['is_day_off']:
            total_day_off_count += 1
        else:
            duration = shift['duration']
            
            if shift['start_time'] is not None and shift['end_time'] is not None:
                total_shifts += 1
                
                if mode == 'fixed_8':
                    total_hours += 8.0 
                else: 
                    total_hours += duration 

    total_salary = round(total_hours * rate, 2)
    
    return {
        'total_hours': round(total_hours, 2),
        'total_shifts': total_shifts,
        'total_salary': total_salary,
        'total_day_off_count': total_day_off_count, 
        'hourly_rate': rate,
        'calculation_mode': mode,
    }

# --- Роуты (Страницы) (Остаются прежними) ---
@app.route('/')
def index():
    if 'user_id' in session:
        if session.get('role') == 'admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('user_dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            
            db.execute("UPDATE users SET last_login = ? WHERE id = ?", 
                       (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), user['id']))
            db.commit()

            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('user_dashboard'))
        else:
            return render_template('login.html', error='Неверный логин или пароль')
    
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def user_dashboard():
    db = get_db()
    user = db.execute("SELECT id, hourly_rate, calculation_mode FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    
    stats = get_user_stats(session['user_id']) 

    return render_template('user_dashboard.html', 
                           username=session['username'],
                           stats=stats,
                           hourly_rate=user['hourly_rate'],
                           calculation_mode=user['calculation_mode'],
                           now=datetime.now())


# --- API для работы со сменами и зарплатой ---

@app.route('/api/shifts/week', methods=['POST'])
@login_required
def save_weekly_shifts():
    user_id = session['user_id']
    data = request.json
    db = get_db()
    
    if not data:
        return jsonify({'success': False, 'message': 'Нет данных для сохранения.'}), 400
        
    first_date_str = data[0]['date']
    
    # --- КЛЮЧЕВАЯ ПРОВЕРКА НА СЕРВЕРЕ ---
    if not is_shift_date_editable(first_date_str):
        # Если дата не редактируема, отклоняем весь пакет
        return jsonify({'success': False, 'message': 'Эту неделю больше нельзя редактировать. Срок истек (00:00 следующего понедельника).'}), 403
    # ------------------------------------

    first_date = datetime.strptime(first_date_str, '%Y-%m-%d')
    start_of_week = first_date - timedelta(days=first_date.weekday())
    end_of_week = start_of_week + timedelta(days=6)
    
    # Удаление старых смен
    db.execute("DELETE FROM shifts WHERE user_id = ? AND date BETWEEN ? AND ?", 
               (user_id, start_of_week.strftime('%Y-%m-%d'), end_of_week.strftime('%Y-%m-%d')))
               
    for shift_data in data:
        shift_date = shift_data['date']
        is_day_off = shift_data.get('is_day_off', False)
        start_time = shift_data.get('start_time')
        end_time = shift_data.get('end_time')
        
        duration = 0.0
        if not is_day_off and start_time and end_time:
            duration = calculate_duration(start_time, end_time)

        db.execute('''
            INSERT INTO shifts (user_id, date, start_time, end_time, duration, is_day_off) 
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, shift_date, start_time, end_time, duration, 1 if is_day_off else 0))

    db.commit()
    return jsonify({'success': True, 'message': 'Недельные смены успешно сохранены!'})


@app.route('/api/profile', methods=['POST'])
@login_required
def update_profile():
    data = request.get_json(silent=True) 
        
    if not data:
        return jsonify({'success': False, 'message': 'Нет данных для сохранения.'}), 400
        
    user_id = session['user_id']
    db = get_db()
    
    rate = data.get('hourly_rate', 0.0)
    mode = data.get('calculation_mode', 'actual')
    
    try:
        rate = float(rate) 
    except (ValueError, TypeError):
        return jsonify({'success': False, 'message': 'Ставка должна быть числом.'}), 400
    
    db.execute("UPDATE users SET hourly_rate = ?, calculation_mode = ? WHERE id = ?", 
               (rate, mode, user_id))
    db.commit()
    
    return jsonify({'success': True, 'message': 'Настройки успешно сохранены.'})


@app.route('/api/stats', methods=['GET'])
@login_required
def get_stats_api():
    month_year = request.args.get('month', datetime.now().strftime('%Y-%m'))
    
    try:
        year, month = map(int, month_year.split('-'))
    except ValueError:
        return jsonify({'success': False, 'message': 'Неверный формат месяца.'}), 400
        
    stats = get_user_stats(session['user_id'], month, year)
    
    return jsonify({'success': True, 'stats': stats})


@app.route('/api/shifts/week', methods=['GET'])
@login_required
def get_weekly_shifts_api():
    user_id = session['user_id']
    start_date_str = request.args.get('start_date', (datetime.now() - timedelta(days=datetime.now().weekday())).strftime('%Y-%m-%d'))
    start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
    end_date = start_date + timedelta(days=6)
    
    db = get_db()
    shifts = db.execute("SELECT * FROM shifts WHERE user_id = ? AND date BETWEEN ? AND ? ORDER BY date ASC", 
                         (user_id, start_date_str, end_date.strftime('%Y-%m-%d'))).fetchall()
    
    result = {shift['date']: dict(shift) for shift in shifts}
    return jsonify({'success': True, 'shifts': result})


@app.route('/admin')
@login_required
@admin_required
def admin_dashboard():
    db = get_db()
    users_db = db.execute("SELECT * FROM users").fetchall()
    
    users = []
    for user_data in users_db:
        stats = get_user_stats(user_data['id'], datetime.now().month, datetime.now().year)
        
        users.append({
            'username': user_data['username'],
            'role': user_data['role'],
            'last_login': user_data['last_login'] if user_data['last_login'] else 'Никогда',
            'total_shifts_count': stats['total_shifts'],
            'total_hours': stats['total_hours']
        })
        
    return render_template('admin_dashboard.html', users=users)


# --- Инициализация при запуске ---
if __name__ == '__main__':
    init_db()
    app.run(debug=True)