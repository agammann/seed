"""Local fixture reduction; execute trusted oracles only."""
import argparse, csv, hashlib, io, json, math, subprocess, sys, tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

def finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError('JSON numbers must be finite')
    # Compare decimal values as written, allowing equivalent spellings like 1.00 and 1.0.
    try:
        original = Decimal(token)
    except InvalidOperation:
        raise ValueError('JSON number outside supported decimal range') from None
    if original != Decimal(json.dumps(value)):
        raise ValueError('JSON number would lose precision when written to the fixture')
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key!r}')
        result[key] = value
    return result


def load_json(text):
    return json.loads(text, object_pairs_hook=unique_object,
                      parse_float=finite_float, parse_constant=finite_float)


def load(path, original=None):
    text = (path.read_bytes() if original is None else original).decode('utf-8-sig')
    if path.suffix.lower() == '.json':
        data = load_json(text)
    elif path.suffix.lower() == '.csv':
        reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        try:
            header = reader.fieldnames
            if not header or any(not name.strip() for name in header) or len(set(header)) != len(header):
                raise ValueError('CSV needs a header with nonempty, unique field names')
            data = []
            for row in reader:
                if None in row:
                    raise ValueError(f'CSV line {reader.line_num}: too many fields')
                if None in row.values():
                    raise ValueError(f'CSV line {reader.line_num}: too few fields')
                data.append(row)
        except csv.Error as e:
            # DictReader.line_num only advances after a successful read.
            raise ValueError(f'CSV line {reader.reader.line_num}: {e}') from e
    else:
        raise ValueError('input must be JSON or CSV')
    if not isinstance(data, list) or any(not isinstance(r, dict) or any(not isinstance(v, (str, int, float, bool, type(None))) for v in r.values()) for r in data): raise ValueError('expected flat records')
    return data

def prepare(rows, policy):
    if not isinstance(policy, dict):
        raise ValueError('policy must be a JSON object')
    fields = policy.get('fields')
    if not isinstance(fields, dict) or not fields or any(v not in ('keep','replace') for v in fields.values()): raise ValueError('fields must map names to keep or replace')
    groups = policy.get('relationships', [])
    if not isinstance(groups, list) or any(not isinstance(g,list) or len(g)<2 or any(not isinstance(f, str) or fields.get(f) != 'replace' for f in g) for g in groups): raise ValueError('invalid relationship groups')
    namespaces = {field: group[0] for group in groups for field in group}
    if len(namespaces) != sum(map(len, groups)):
        raise ValueError('overlapping relationship groups')
    maps = {}; output = []
    for row in rows:
        out = {}
        for field, mode in fields.items():
            if field not in row: continue
            value = row[field]
            if mode == 'replace' and value is not None:
                mapping = maps.setdefault(namespaces.get(field, field), {})
                key = (type(value).__name__, json.dumps(value, allow_nan=False))
                if key not in mapping: mapping[key] = 'seed_' + str(len(mapping)+1)
                value = mapping[key]
            out[field] = value
        output.append(out)
    return output

def encode(rows, suffix, fields):
    if suffix == '.json': return (json.dumps(rows,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode()
    f = io.StringIO(newline='')
    # The default CRLF terminator also quotes lone carriage returns on older Python.
    writer = csv.DictWriter(f, fieldnames=list(fields))
    writer.writeheader()
    writer.writerows(rows)
    return f.getvalue().encode('utf-8')

def output_paths(source, output):
    return output / ('fixture' + source.suffix.lower()), output / 'receipt.json'

def run(source, policy_path, output, command, timeout=5, budget=100):
    source, policy_path, output = map(Path,(source,policy_path,output))
    suffix = source.suffix.lower()
    if not math.isfinite(timeout) or timeout <= 0 or budget < 4: raise ValueError('timeout must be finite and positive and budget at least 4')
    if command.count('{input}') != 1: raise ValueError('command needs exactly one {input} argument')
    if output.exists(): raise ValueError('output already exists')
    original = source.read_bytes()
    rows = load(source, original)
    policy = load_json(policy_path.read_text(encoding='utf-8'))
    candidate = prepare(rows, policy)
    fields = policy['fields']
    calls = 0
    with tempfile.TemporaryDirectory(prefix='seed-') as tmp:
        path=Path(tmp)/('candidate'+suffix)
        def oracle(contents):
            nonlocal calls
            calls += 1
            path.write_bytes(contents)
            try: p=subprocess.run([str(path) if a=='{input}' else a for a in command],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout,shell=False)
            except (OSError,subprocess.TimeoutExpired) as e: raise ValueError('oracle failed or timed out') from e
            return p.returncode
        baseline = oracle(original)
        if baseline<=0: raise ValueError('original did not produce a normal nonzero failure')
        if oracle(original) != baseline: raise ValueError('original failure is unstable')
        if oracle(encode(candidate, suffix, fields)) != baseline: raise ValueError('policy transformation changed failure')
        i=0
        while i<len(candidate) and calls<budget-1:
            trial=candidate[:i]+candidate[i+1:]
            if oracle(encode(trial, suffix, fields)) == baseline: candidate=trial
            else: i+=1
        fixture = encode(candidate, suffix, fields)
        if oracle(fixture) != baseline: raise ValueError('final failure is unstable')
    output.mkdir(parents=True)
    fixture_path, receipt_path = output_paths(source, output)
    fixture_path.write_bytes(fixture)
    receipt={'status':'REVIEW_REQUIRED','privacy_guarantee':False,'failure_exit_code':baseline,'oracle_calls':calls,'input_records':len(rows),'output_records':len(candidate),'fixture_sha256':hashlib.sha256(fixture).hexdigest(),'note':'Review all retained data and derived facts before sharing.'}
    receipt_path.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8'); return receipt

def main():
    p=argparse.ArgumentParser(); p.add_argument('--trust-oracle',action='store_true'); p.add_argument('--timeout',type=float,default=5); p.add_argument('--budget',type=int,default=100); p.add_argument('input'); p.add_argument('policy'); p.add_argument('output'); p.add_argument('command',nargs=argparse.REMAINDER)
    a=p.parse_args()
    if not a.trust_oracle: p.error('--trust-oracle is required')
    cmd=a.command[1:] if a.command[:1]==['--'] else a.command
    try:
        receipt = run(a.input, a.policy, a.output, cmd, a.timeout, a.budget)
        print(json.dumps(receipt, indent=2), flush=True)
        fixture_path, receipt_path = output_paths(Path(a.input), Path(a.output))
        print(f'Review both files before sharing.\n{fixture_path}\n{receipt_path}', file=sys.stderr)
    except (ValueError,OSError,csv.Error) as e: print('Seed: '+str(e),file=sys.stderr); return 1
    return 0
if __name__=='__main__': sys.exit(main())
