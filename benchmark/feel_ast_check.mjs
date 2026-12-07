/**
 * FEEL syntax/AST reader for validate_json_feel.py.
 * One JSON line in -> one JSON line out. Reads from stdin, emits on stdout.
 * Uses separate Lezer grammar entry points and DOES check error-recovery nodes.
 * This module does not execute FEEL expressions or claim semantic correctness.
 */
import readline from 'node:readline';
import { parser } from '@bpmn-io/lezer-feel';

const expression = parser.configure({ top: 'Expression' });
const unary = parser.configure({ top: 'UnaryTests' });

function parseOne(req) {
  const { id, text, grammar } = req;
  if (grammar !== 'Expression' && grammar !== 'UnaryTests') throw new Error('Invalid grammar');
  if (typeof text !== 'string' || !text.trim()) throw new Error('Empty FEEL expression');
  const tree = (grammar === 'UnaryTests' ? unary : expression).parse(text);
  const cursor = tree.cursor();
  const nodes = [];
  const errors = [];
  const stack = [];
  do {
    const n = { type: cursor.type.name, from: cursor.from, to: cursor.to,
      fragment: text.slice(cursor.from, cursor.to) };
    // Tree cursor.next() visits nodes in preorder. Track parent indices by spans;
    // equal ranges can be nested, e.g. Expression -> BooleanLiteral.
    while (stack.length && !(nodes[stack.at(-1)].from <= n.from && nodes[stack.at(-1)].to >= n.to)) stack.pop();
    n.parent = stack.length ? stack.at(-1) : null;
    nodes.push(n);
    stack.push(nodes.length - 1);
    if (cursor.type.isError || cursor.type.name === '⚠') {
      errors.push({ from: n.from, to: n.to, fragment: n.fragment });
    }
  } while (cursor.next());
  return { id, ok: !errors.length, errors, nodes };
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
  if (!line.trim()) continue;
  let id = null, out;
  try { const req = JSON.parse(line); id = req.id; out = parseOne(req); }
  catch (e) { out = { id, ok: false, errors: [{ message: String(e) }], nodes: [] }; }
  process.stdout.write(JSON.stringify(out) + '\n');
}
