import json, subprocess, sys, tempfile, unittest
from pathlib import Path
import seed
class SeedTests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup); self.p=Path(self.t.name); self.oracle=self.p/'oracle.py'; self.oracle.write_text("import csv,json,sys\np=sys.argv[1]\nr=json.load(open(p)) if p.endswith('.json') else list(csv.DictReader(open(p)))\nsys.exit(7 if any(x.get('bug')=='yes' for x in r) else 0)\n"); self.policy=self.p/'policy.json'; self.policy.write_text(json.dumps({'fields':{'bug':'keep','id':'replace','owner':'replace'},'relationships':[['id','owner']]})); self.cmd=[sys.executable,str(self.oracle),'{input}']
 def test_json(self):
  source=self.p/'x.json'; source.write_text(json.dumps([{'bug':'no','id':'CANARY1','secret':'PRIVATE'}, {'bug':'yes','id':'CANARY2','owner':'CANARY2','secret':'PRIVATE'}])); r=seed.run(source,self.policy,self.p/'out',self.cmd); text=(self.p/'out/fixture.json').read_text(); rows=json.loads(text); self.assertEqual(len(rows),1); self.assertEqual(rows[0]['id'],rows[0]['owner']); self.assertNotIn('CANARY',text); self.assertNotIn('PRIVATE',text); self.assertFalse(r['privacy_guarantee'])
 def test_csv(self):
  source=self.p/'x.csv'; source.write_text('bug,id,secret\nno,CANARY1,PRIVATE\nyes,CANARY2,PRIVATE\n'); r=seed.run(source,self.policy,self.p/'out',self.cmd); self.assertEqual(r['output_records'],1); self.assertNotIn('PRIVATE',(self.p/'out/fixture.csv').read_text())
 def test_csv_keeps_embedded_carriage_return(self):
  source = self.p / 'x.csv'
  source.write_bytes(b'bug,note\nno,drop\nyes,"north\rsouth"\n')
  self.policy.write_text('{"fields":{"bug":"keep","note":"keep"}}', encoding='utf-8')
  out = self.p / 'out'
  receipt = seed.run(source, self.policy, out, self.cmd)
  rows = seed.load(out / 'fixture.csv')
  self.assertEqual(len(rows), receipt['output_records'])
  self.assertEqual(rows, [{'bug':'yes', 'note':'north\rsouth'}])

 def test_csv_utf8_bom_preserves_the_first_kept_field(self):
  source = self.p / 'excel.csv'
  original = 'id,bug\r\nno-case,no\r\nkeep-this,yes\r\n'.encode('utf-8-sig')
  source.write_bytes(original)
  self.policy.write_text('{"fields":{"id":"keep","bug":"keep"}}', encoding='utf-8')
  out = self.p / 'excel-output'
  receipt = seed.run(source, self.policy, out, self.cmd)
  self.assertEqual(receipt['output_records'], 1)
  self.assertEqual((out / 'fixture.csv').read_text(encoding='utf-8'), 'id,bug\nkeep-this,yes\n')
  self.assertEqual(source.read_bytes(), original)

 def test_cli_rejects_malformed_csv_before_oracle(self):
  source = self.p / 'input.csv'
  oracle = self.oracle.read_text()
  for case, data, line in [
   ('unclosed', 'bug,id,secret\nyes,x,"unterminated\nno,y,last', 3),
   ('short', 'bug,id,secret\nyes,x\n', 2),
   ('wide', 'bug,id,secret\nyes,x,\nno,y,last,extra\n', 3),
  ]:
   with self.subTest(case=case):
    source.write_text(data, encoding='utf-8')
    output, marker = self.p / case, self.p / (case + '-ran')
    self.oracle.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n' + oracle)
    command = [sys.executable, seed.__file__, '--trust-oracle', str(source),
               str(self.policy), str(output), '--', *self.cmd]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    self.assertEqual(result.returncode, 1)
    self.assertTrue(result.stderr.startswith(f'Seed: CSV line {line}: '), result.stderr)
    self.assertEqual(result.stdout, '')
    self.assertFalse(output.exists())
    self.assertFalse(marker.exists())

 def test_csv_preserves_quoted_and_empty_fields(self):
  source = self.p / 'input.csv'
  source.write_bytes('bug,id,secret\r\nyes,"x,y",\r\nno,z,"first\r\nlast"\r\n'.encode('utf-8-sig'))
  self.assertEqual(seed.load(source), [
   {'bug':'yes', 'id':'x,y', 'secret':''},
   {'bug':'no', 'id':'z', 'secret':'first\r\nlast'},
  ])

 def test_cli_reports_oversized_csv_fields(self):
  import csv
  source = self.p / 'large.csv'
  source.write_text('bug,id\nyes,' + 'a' * (csv.field_size_limit() + 1))
  out = self.p / 'out'
  result = subprocess.run([sys.executable, seed.__file__, '--trust-oracle', str(source),
                           str(self.policy), str(out), '--', *self.cmd], capture_output=True, text=True)
  self.assertEqual(result.returncode, 1)
  self.assertTrue(result.stderr.startswith('Seed: '), result.stderr)
  self.assertFalse(out.exists())

 def test_cli_accepts_mixed_case_extensions_and_writes_canonical_fixture_name(self):
  for uppercase, canonical, content in [
   ('.CSV', '.csv', 'bug,id\nyes,fictional\n'),
   ('.JsOn', '.json', '[{"bug":"yes","id":"fictional"}]'),
  ]:
   with self.subTest(suffix=uppercase):
    source = self.p / ('input' + uppercase)
    source.write_text(content, encoding='utf-8')
    out = self.p / ('reduced-' + canonical[1:])
    command = [sys.executable, seed.__file__, '--trust-oracle', str(source),
               str(self.policy), str(out), '--', *self.cmd]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    self.assertEqual(result.returncode, 0, result.stderr)
    fixture = out / ('fixture' + canonical)
    self.assertEqual(seed.load(fixture), [{'bug':'yes','id':'seed_1'}] if canonical == '.json'
                     else [{'bug':'yes','id':'seed_1','owner':''}])
    self.assertEqual(json.loads(result.stdout)['failure_exit_code'], 7)
    self.assertIn(str(fixture), result.stderr.splitlines())

 def test_cli_prints_review_paths_separately_from_receipt(self):
  for suffix, data in [('.json', '[{"bug":"yes"}]'), ('.csv', 'bug\nyes\n')]:
   with self.subTest(suffix=suffix):
    source = self.p / ('input' + suffix)
    source.write_text(data, encoding='utf-8')
    output = self.p / 'review files' / suffix[1:]
    command = [sys.executable, seed.__file__, '--trust-oracle', str(source),
               str(self.policy), str(output), '--', *self.cmd]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    self.assertEqual(result.returncode, 0, result.stderr)
    receipt = output / 'receipt.json'
    self.assertEqual(result.stdout, receipt.read_text(encoding='utf-8'))
    self.assertEqual(json.loads(result.stdout)['status'], 'REVIEW_REQUIRED')
    self.assertFalse(json.loads(result.stdout)['privacy_guarantee'])
    for path in (output / ('fixture' + suffix), receipt):
     self.assertTrue(path.is_file())
     self.assertIn(str(path), result.stderr.splitlines())
    failed = subprocess.run(command, capture_output=True, text=True, timeout=15)
    self.assertEqual(failed.returncode, 1)
    self.assertEqual(failed.stdout, '')
    self.assertNotIn('receipt.json', failed.stderr)

 def test_changed_failure_rejected(self):
  source=self.p/'x.json'; source.write_text('[{"bug":"yes"}]'); self.policy.write_text('{"fields":{"bug":"replace"}}');
  with self.assertRaisesRegex(ValueError,'transformation'): seed.run(source,self.policy,self.p/'out',self.cmd)
  self.assertFalse((self.p/'out').exists())
 def test_no_failure(self):
  source=self.p/'x.json'; source.write_text('[{"bug":"no"}]');
  with self.assertRaises(ValueError): seed.run(source,self.policy,self.p/'out',self.cmd)
 def test_invalid_relationship(self):
  with self.assertRaises(ValueError): seed.prepare([],{'fields':{'a':'keep','b':'replace'},'relationships':[['a','b']]})
 def test_malformed_policy_is_rejected_cleanly(self):
  with self.assertRaisesRegex(ValueError, 'policy must be a JSON object'):
   seed.prepare([], [])
  with self.assertRaisesRegex(ValueError, 'invalid relationship groups'):
   seed.prepare([], {'fields': {'a': 'replace'}, 'relationships': [['a', []]]})

 def test_duplicate_json_keys_rejected_before_oracle(self):
  source, output = self.p / 'input.json', self.p / 'out'
  marker = self.p / 'oracle-ran'
  self.oracle.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
  for data, policy, key in [
   (r'[{"bug":"no","b\u0075g":"yes"}]', '{"fields":{"bug":"keep"}}', 'bug'),
   ('[]', '{"fields":{},"fields":{"bug":"keep"}}', 'fields'),
   ('[]', '{"fields":{"id":"replace","id":"keep"}}', 'id'),
  ]:
   with self.subTest(key=key):
    source.write_text(data)
    self.policy.write_text(policy)
    with self.assertRaisesRegex(ValueError, f"duplicate JSON key: '{key}'"):
     seed.run(source, self.policy, output, self.cmd)
    self.assertFalse(marker.exists())
    self.assertFalse(output.exists())

 def test_ambiguous_csv_headers_are_rejected(self):
  source = self.p / 'x.csv'
  for content in ('bug,id,id\nyes,first,last\n', 'bug,\nyes,value\n', ''):
   with self.subTest(content=content):
    source.write_text(content, encoding='utf-8')
    with self.assertRaisesRegex(ValueError, 'unique field names'):
     seed.load(source)

 def test_oracle_baseline_checks_the_exact_original_bytes(self):
  source = self.p / 'compact.json'
  original = b'[{"bug":"yes"}]'
  source.write_bytes(original)
  self.oracle.write_text(
   'import json, sys\n'
   'from pathlib import Path\n'
   'data = Path(sys.argv[1]).read_bytes()\n'
   'sys.exit(7 if b"\\n" in data and any(row.get("bug") == "yes" for row in json.loads(data)) else 0)\n',
   encoding='utf-8',
  )
  with self.assertRaisesRegex(ValueError, 'original did not produce'):
   seed.run(source, self.policy, self.p / 'out', self.cmd)
  self.assertFalse((self.p / 'out').exists())
  self.assertEqual(source.read_bytes(), original)

 def test_cli_rejects_nonfinite_numbers_before_oracle(self):
  source = self.p / 'numbers.json'
  marker = self.p / 'oracle-ran'
  self.oracle.write_text(
   f'from pathlib import Path\nPath({str(marker)!r}).touch()\n'
   'import json, sys\n'
   'rows = json.load(open(sys.argv[1], encoding="utf-8"))\n'
   'sys.exit(7 if any(row.get("bug")=="yes" for row in rows) else 0)\n',
   encoding='utf-8',
  )
  self.policy.write_text('{"fields":{"bug":"keep","value":"keep"}}', encoding='utf-8')
  output = self.p / 'out'
  command = [sys.executable, seed.__file__, '--trust-oracle', str(source),
             str(self.policy), str(output), '--', *self.cmd]
  for number in ('1e400', '-1e400', 'NaN', 'Infinity', '-Infinity'):
   with self.subTest(number=number):
    source.write_text('[{"bug":"yes","value":'+number+'}]', encoding='utf-8')
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    self.assertEqual(result.returncode, 1, result.stdout)
    self.assertIn('JSON numbers must be finite', result.stderr)
    self.assertEqual(result.stdout, '')
    self.assertFalse(marker.exists())
    self.assertFalse(output.exists())
  source.write_text('[{"bug":"yes","value":-1.25e200}]', encoding='utf-8')
  result = subprocess.run(command, capture_output=True, text=True, timeout=15)
  self.assertEqual(result.returncode, 0, result.stderr)
  self.assertTrue(marker.exists())
  self.assertEqual(seed.load(output / 'fixture.json'), [{'bug':'yes','value':-1.25e200}])

 def test_lossy_json_numbers_rejected_before_oracle(self):
  source = self.p / 'amounts.json'
  marker = self.p / 'oracle-ran'
  self.oracle.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n' +
                         self.oracle.read_text())
  self.policy.write_text('{"fields":{"bug":"keep","amount":"keep"}}')
  for number in ('9007199254740993.0', '1e-400', '-1e-400', '0.1234567890123456789'):
   with self.subTest(number=number):
    output = self.p / ('out-' + number)
    original = ('[{"bug":"yes","amount":' + number + '}]').encode()
    source.write_bytes(original)
    with self.assertRaisesRegex(ValueError, 'precision'):
     seed.run(source, self.policy, output, self.cmd)
    self.assertFalse(marker.exists())
    self.assertFalse(output.exists())
    self.assertEqual(source.read_bytes(), original)

 def test_exact_json_numbers_survive_reduction(self):
  source = self.p / 'amounts.json'
  source.write_text('[{"bug":"no"},{"bug":"yes","id":9007199254740993,"amount":1.00e-1}]')
  self.policy.write_text('{"fields":{"bug":"keep","id":"keep","amount":"keep"}}')
  output = self.p / 'out'
  seed.run(source, self.policy, output, self.cmd)
  self.assertEqual(seed.load(output / 'fixture.json'),
                   [{'bug':'yes', 'id':9007199254740993, 'amount':0.1}])

 def test_encode_rejects_nonfinite_numbers(self):
  for value in (float('nan'), float('inf'), -float('inf')):
   with self.subTest(value=value), self.assertRaises(ValueError):
    seed.encode([{'value':value}], '.json', {'value':'keep'})

 def test_existing_output(self):
  source=self.p/'x.json'; source.write_text('[{"bug":"yes"}]'); (self.p/'out').mkdir()
  with self.assertRaises(ValueError): seed.run(source,self.policy,self.p/'out',self.cmd)
 def test_second_bug(self):
  source=self.p/'x.json'; source.write_text('[{"bug":"yes","id":"CANARY"},{"bug":"yes","id":"OTHER"}]'); self.oracle.write_text("import json,sys\nr=json.load(open(sys.argv[1])); sys.exit(9 if len(r)>=2 and all(x.get('bug')=='yes' for x in r) else 0)\n"); r=seed.run(source,self.policy,self.p/'out',self.cmd); self.assertEqual(r['failure_exit_code'],9); self.assertEqual(r['output_records'],2)
if __name__=='__main__': unittest.main()
