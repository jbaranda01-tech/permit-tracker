"""Report ordering: units in natural unit-number order, reports oldest first.

Run from the repo root:  python3 -m pytest -q tests/test_report_order.py
Boots the real app against a throwaway SQLite DB and logs in as admin.
"""
import os
import pathlib
import sys
import tempfile
import uuid
from datetime import datetime

REPO = pathlib.Path(__file__).resolve().parents[1]
DB = pathlib.Path(tempfile.mkdtemp(prefix='permit-tracker-test-')) / 'test_report_order.db'
os.environ['SECRET_KEY'] = 'test'
os.environ['DATABASE_URL'] = 'sqlite:///' + str(DB)
os.environ.pop('DATABASE_PRIVATE_URL', None)
os.environ['ENABLE_SCHEDULER'] = 'false'
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402
import app as appmod  # noqa: E402
from models import db, Employee, Equipment, Issue, User  # noqa: E402

app = appmod.app
app.config['TESTING'] = True

# The test files share one app process (and DB) under a full `pytest tests/`
# run, so unit numbers carry a random prefix and assertions filter to our rows.
_RUN = 'RO' + uuid.uuid4().hex[:6] + '-'
UNITS = ('2', '12', '100')


@pytest.fixture(scope='module')
def client():
    from werkzeug.security import generate_password_hash
    with app.app_context():
        if not User.query.filter_by(username='admin').first():
            db.session.add(User(username='admin', email='admin@example.com', role='admin',
                                password_hash=generate_password_hash('admin123', method='pbkdf2:sha256')))
            db.session.commit()
    c = app.test_client()
    r = c.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=True)
    assert r.status_code == 200
    return c


@pytest.fixture(scope='module')
def fleet():
    """Units 100, 12, 2 (inserted out of order), each with three open issues
    inserted newest-first."""
    with app.app_context():
        driver = Employee(name=_RUN + 'Driver', company='LB', status='activo')
        db.session.add(driver)
        db.session.flush()
        ids = {}
        for unit in ('100', '12', '2'):
            eq = Equipment(company='LB', unit_number=_RUN + unit, make='ZZ' + unit,
                           model='Camion', equipment_class='truck', status='activo')
            db.session.add(eq)
            db.session.flush()
            ids[unit] = eq.id
            for month in (9, 3, 6):
                db.session.add(Issue(
                    equipment_id=eq.id, reported_by_employee_id=driver.id,
                    category='otro', severity='media',
                    description=f'{_RUN}{unit} mes {month}', current_status='reportado',
                    reported_at=datetime(2026, month, 1)))
        db.session.commit()
        return ids


def test_issues_by_unit_number_then_oldest_first(fleet):
    with app.app_context():
        _, _, issues, _ = appmod._gather_report_data('issues', 'LB')
        mine = [i for i in issues if i.equipment_id in fleet.values()]
        assert [i.equipment.unit_number for i in mine] == [
            _RUN + u for u in UNITS for _ in range(3)]
        assert [i.reported_at.month for i in mine] == [3, 6, 9] * 3


def test_equipment_by_unit_number(fleet):
    with app.app_context():
        _, equipment, _, _ = appmod._gather_report_data('equipment', '')
        mine = [e.unit_number for e in equipment if e.id in fleet.values()]
        assert mine == [_RUN + u for u in UNITS]


def test_pdf_renders_in_that_order(client, fleet):
    r = client.get('/report/pdf?type=issues')
    assert r.status_code == 200
    if r.mimetype == 'text/html':  # local fallback when WeasyPrint is absent
        body = r.get_data(as_text=True)
        pos = [body.index(f'{_RUN}{u} mes 3') for u in UNITS]
        assert pos == sorted(pos)
