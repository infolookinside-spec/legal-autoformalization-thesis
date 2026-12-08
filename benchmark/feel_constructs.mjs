/**
 * FEEL grammar helper. Reads one JSON object per line on stdin and returns one
 * JSON object per line on stdout. Python orchestrates the full workflow.
 *
 * Lezer uses an error-recovering parser: check error nodes explicitly.
 * A Lezer AST is syntactic, not a guarantee of runtime DMN semantics.
 */
import readline from 'node:readline';
import { parser } from '@bpmn-io/lezer-feel';

const expressionParser = parser.configure({ top: 'Expression' });
const unaryParser = parser.configure({ top: 'UnaryTests' });

function classify(text, grammar) {
  const tree = (grammar === 'UnaryTests' ? unaryParser : expressionParser).parse(text);
  const nodes = [];
  const cursor = tree.cursor();
  let bad = false;
  do {
    if (cursor.type.isError) bad = true;
    nodes.push({ type: cursor.type.name, from: cursor.from, to: cursor.to,
      fragment: text.slice(cursor.from, cursor.to) });
  } while (cursor.next());
  if (bad) return { error: 'Lezer syntax error' };

  const counts = {};
  const emit = (name) => { counts[name] = (counts[name] || 0) + 1; };
  const wraps = (a, b) => a.from <= b.from && a.to >= b.to;
  const enclosed = (node, type) => nodes.some(n => n.type === type && wraps(n, node));
  for (const n of nodes) {
    const frag = n.fragment.trim();
    const fixed = {
      BooleanLiteral: 'literal.boolean', StringLiteral: 'literal.string',
      NumericLiteral: 'literal.number', null: 'literal.null',
      Wildcard: 'unary.wildcard', IfExpression: 'conditional.if_then_else',
      Conjunction: 'logic.and', Disjunction: 'logic.or',
      SimplePositiveUnaryTest: 'unary.comparison'
    };
    if (fixed[n.type]) { emit(fixed[n.type]); continue; }
    if (n.type === 'CompareOp') {
      const op = {'=':'eq','!=':'ne','<':'lt','<=':'le','>':'gt','>=':'ge'}[frag];
      if (!op) return { error: `Unknown comparison operator ${frag}` };
      emit(`comparison.${op}`);
    }
    if (n.type === 'FunctionInvocation') {
      const name = nodes.filter(s => s.type === 'VariableName' && wraps(n, s))
        .sort((a, b) => a.from - b.from || a.to - b.to)[0];
      if (!name) return { error: `Function call without name: ${frag}` };
      emit('function.' + name.fragment.toLowerCase().trim().replace(/\s+/g,' '));
    }
    if (n.type === 'not') emit(enclosed(n, 'UnaryTests') ? 'unary.negation_token' : 'logic.not_token');
    if (n.type === 'ArithOp') {
      // '-': an input wildcard is NOT arithmetic subtraction.
      if (nodes.some(s => s.type === 'Wildcard' && s.from === n.from && s.to === n.to)) continue;
      if (!enclosed(n, 'ArithmeticExpression')) return { error: `Unresolved arithmetic operator: ${frag}` };
      const op = {'+':'add','-':'subtract','*':'multiply','/':'divide','**':'power'}[frag];
      if (!op) return { error: `Unknown arithmetic operator: ${frag}` };
      emit(`arithmetic.${op}`);
    }
    if (n.type === 'PositiveUnaryTests') {
      const alternatives = nodes.filter(s => s.type === 'PositiveUnaryTest' && wraps(n, s));
      if (alternatives.length > 1) emit('unary.value_alternatives');
    }
  }
  return { constructs: counts };
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
  if (!line.trim()) continue;
  const r = JSON.parse(line);
  let outcome;
  try { outcome = classify(r.text, r.grammar); }
  catch(e) { outcome = { error: String(e) }; }
  process.stdout.write(JSON.stringify({id:r.id, ...outcome})+'\n');
}
