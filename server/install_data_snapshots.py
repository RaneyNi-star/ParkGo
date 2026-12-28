"""Install SQL snapshot objects without reinitializing the business database."""
from pathlib import Path

from db import BASE_DIR, CONFIG
from init_db import find_mysql, run_sql_file


def install():
    mysql = find_mysql()
    if not mysql:
        raise RuntimeError('mysql client not found; add its bin directory to PATH')
    admin = CONFIG['admin_mysql']
    source = Path(BASE_DIR) / 'database' / '05_data_snapshots.sql'
    code, out, err = run_sql_file(mysql, admin['host'], admin['port'], admin['user'],
                                 admin.get('password', ''), str(source))
    if code:
        raise RuntimeError(err)
    if out:
        print(out)
    print('Installed parking_backup snapshots; daily at 01:00 in the MySQL event time zone.')
    print('Existing business data and existing snapshots were preserved.')


if __name__ == '__main__':
    install()
