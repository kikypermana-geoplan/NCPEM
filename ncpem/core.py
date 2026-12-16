# SPDX-License-Identifier: GPL-2.0-or-later
import csv

PROFILES = ('MCZ', 'RCZ', 'SICZ', 'HTCZ', 'ReCZ')
COLORS = {'SE':'#165962', 'ME':'#7bbab1', 'IE':'#ebca8c', 'NE':'#ced6df', 'NA':'#eeeeee'}
FIELDS = ['Kode_BIG', 'Provinsi'] + [p+'_status' for p in PROFILES]


def key(value):
    code = str(value).strip()
    if code.isascii() and code.isdigit() and len(code) <= 2:
        return code.zfill(2)
    raise ValueError('Expected a one- or two-digit province code')


def load(path):
    data = {}
    with open(path, encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not set(FIELDS).issubset(fields):
            raise ValueError('Required unique columns: ' + ', '.join(FIELDS))
        for row in reader:
            try:
                code = key(row['Kode_BIG'])
                name = (row['Provinsi'] or '').strip()
                values = [(row[f] or '').strip().upper() for f in FIELDS[2:]]
                if None in row or code in data or not name or name[0] in '=+-@':
                    raise ValueError('Duplicate code, invalid name or extra columns')
                if set(values)-COLORS.keys() or ('NA' in values and len(set(values)) != 1):
                    raise ValueError('Invalid statuses or partial NA')
                data[code] = [code, name] + values
            except ValueError as error:
                raise ValueError(f'Line {reader.line_num}: {error}') from error
    if not data:
        raise ValueError('Empty matrix')
    return data
