---
name: test-first
description: Use when implementing any feature or bugfix, before you write implementation code
---

# Test-first development (TDD)

A test you have never watched fail gives you no assurance that it checks the right thing. So the loop runs in a fixed order: write the test, watch it fail, then write the least code that passes.

A claim that you kept to the intent never excuses a skipped step. Skipping any step breaks the rule, whatever purpose you served.

## The first rule

```
No production code exists until a failing test asks for it.
```

If you wrote production code in this task before its test:

1. Delete it, and keep no copy to refer back to.
2. Write the failing test without opening or adapting the deleted code.
3. Implement fresh, guided only by the tests.

None of these steps has an exception.

## When to use it

Use this skill for new features, bug fixes, refactoring, and behavior changes. Start before you write any implementation code.

Ask your human partner first about throwaway prototypes, generated code, and configuration files. Those three may skip the cycle, but only with agreement.

The thought "I will skip it this once" is a rationalization. Stop when you notice it.

## The cycle

```dot
digraph cycle {
  rankdir=LR;
  red [label="RED: write a failing test", shape=box, style=filled, fillcolor="#f8c8c8"];
  failing [label="Fails\nfor the right reason?", shape=diamond];
  green [label="GREEN: minimal code", shape=box, style=filled, fillcolor="#c8f0c8"];
  passing [label="Run 1 green\nand clean?", shape=diamond];
  refactor [label="REFACTOR\ntidy the code", shape=box, style=filled, fillcolor="#d8d8ff"];
  next [label="More behavior\nto build?", shape=diamond];
  full [label="Run 2, once:\nthe whole suite", shape=box];

  red -> failing;
  failing -> red [label="wrong failure"];
  failing -> green [label="right failure"];
  green -> passing;
  passing -> green [label="no"];
  passing -> refactor [label="yes"];
  refactor -> passing [label="stay green"];
  passing -> next;
  next -> red [label="yes"];
  next -> full [label="no"];
}
```

### RED: one failing test

Write one minimal test for the behavior you intend to build. It needs three properties:
- It covers one behavior.
- Its name says what happens.
- It runs real code. A mock appears only when you cannot avoid it.

The good test below calls `grossPrice` and compares its result with a figure computed by hand. Before the feature exists, `grossPrice` is a stub that returns a wrong number. The assertion therefore fails.

```typescript
test('adds 20 percent VAT to a net price', () => {
  expect(grossPrice(100)).toBe(120);
});
```

The bad test has a vague name. It builds a mock in place of the price function, calls it once, and counts the calls. `grossPrice` never runs.

```typescript
test('price works', () => {
  const price = jest.fn().mockReturnValue(120);
  price(100);
  expect(price).toHaveBeenCalledTimes(1);
});
```

The red step adds or changes test files only. It may add a new source file as a stub that loads and returns a wrong value. It edits no existing non-test file, type declarations included. When the test needs a member the type lacks, reach it through a cast in the test, as in `{ ...user, nickname: 'Al' } as unknown as User`.

When a case you were given contradicts the stated rule or another case, stop before you write its test. Name the case and ask which side is right. A red test that asserts the wrong behaviour drives the code toward it.

The rules in [core.md](core.md) govern every red step.

### Verify RED (mandatory)

You always run this step. Run the new test.

```bash
npm test src/example/example.test.ts
```

Check three things:
- The test fails on its assertion. A thrown error does not count, even when the runner prints FAIL. If the code under test throws, assert on that first, as in `expect(() => applyCoupon('')).not.toThrow()`. If a stub throws `not implemented`, make it return a wrong value instead.
- The failure message is the one you expected.
- A missing feature causes the failure, not a typo.

A passing test covers behavior that already exists. Keep production code that was in the repository before this task started. Fix the test, or report that the behavior already exists. An erroring test needs its error fixed. Rerun until it fails the right way.

### GREEN: the simplest passing code

Write the least code that satisfies the test. For the VAT test, that is one line.

```typescript
export const grossPrice = (net: number): number => net * 1.2;
```

The over-built version adds three options that no test requested.

```typescript
export function grossPrice(
  net: number,
  opts: { currency?: string; rounding?: 'up' | 'down'; rateTable?: Record<string, number> } = {},
): number {
  return net * 1.2;
}
```

Do not add features, refactor other code, or improve anything the test does not demand.

### Verify GREEN (mandatory)

You never skip this step either. Run 1 belongs to every cycle. Run 2 happens once for the whole change.

Run 1 repeats the RED command on the new test, together with the existing tests of the code you changed:

```bash
npm test src/example/example.test.ts
```

Run 2 is the project's own test command with no file argument. That is bare `pytest`, `npm test`, `cargo test`, or the repo's equivalent. It comes after the last cycle, never inside one. Do it even when the task named a single test file. The task's scope sets what you deliver. Verification still covers the whole suite.

Read the CI config to learn where run 2 happens:

| The CI config | Run 2 |
|---|---|
| Runs the whole suite on pull requests or branch pushes | That CI run is run 2, even when nothing is pushed yet. Start no local one. |
| Has no such run, or runs only part of the suite | Run it yourself before you call the change done. |

Until you have read the result of run 2, report it as open. Claim nothing about the whole suite. An open run 2 is no reason to commit, push or open a pull request that nobody asked for.

Act on what the runs show:

| Result | Action |
|---|---|
| The new test is red | Change the code. Leave the test as written. |
| Another test is red, and you have not run it on the commit your change started from | Run its file on that commit first, in a separate worktree with that commit's own dependencies installed. Then take one of the next two rows. |
| Another test is red, and on that commit it passes or fails in another way | Your change broke it. Fix it now. A green new test is not a green suite. |
| Another test is red, it fails on that commit in the same way, and your task does not name it | Leave that test and its code alone. Name it in your report as red before your change. Then go on as after a green run. |
| The output shows any other error or warning | Clear it. Green also means clean output. |
| Run 1 is green and clean | Move on to REFACTOR. |
| Run 2 is green and clean | Go through the completion checklist. |

Your report lists every red test from run 2 by name, including ones you did not cause. A count alone is not enough. Leaving a red test out makes the report false.

### REFACTOR: clean up

Refactor only after green. You may remove duplication, improve names, and extract helpers. Keep the tests green and add no behavior.

### Repeat

Take the next piece of behavior and write its failing test.

## Worked example: a bug fix

The bug: `addToCart` accepts a quantity of zero.

RED. The test passes a quantity of zero and expects the error `Quantity must be positive`.

```typescript
test('rejects a zero quantity', () => {
  expect(addToCart({ sku: 'A1', quantity: 0 }).error).toEqual('Quantity must be positive');
});
```

Verify RED runs the test file:

```bash
npm test src/cart/add-to-cart.test.ts
```

The run fails on the assertion:

```text
FAIL: expected 'Quantity must be positive', got undefined
```

GREEN. A guard at the top of `addToCart` returns that error when the quantity is not above zero. The rest of the function stays as it was.

```typescript
if (!(line.quantity > 0)) {
  return { error: "Quantity must be positive" };
}
```

Run 1 of Verify GREEN repeats that command:

```bash
npm test src/cart/add-to-cart.test.ts
```

The run passes:

```text
PASS
```

REFACTOR. If more fields need the same kind of check, extract the validation.

The fix needs no second cycle, so run 2 follows.

## Code blocks you show

A code block holds only code. The sentence before it names the file, and says whether to copy the code or avoid it: "The test goes in `src/time.test.ts`:" or "Do not write this over-built version:". A file path or a verdict written as a comment inside the block gets copied into the file along with the code.

## Debugging

You found a bug? Write a failing test that reproduces it, then run the cycle. That test proves the fix, and it stops the bug from coming back.

Never fix a bug without a test.

## What a good test looks like

| Trait | Good | Bad |
|---|---|---|
| Minimal | Covers one thing. An "and" in the name means split it. | `validates email and domain and whitespace` |
| Clear | The name describes the behavior. | `test1` |
| Shows intent | Demonstrates the API you want. | Hides what the code should do. |

When you write or change any test, read [writing-good-tests.md](writing-good-tests.md). Its rules keep tests honest. Its gate checks include these four:
- Before writing the test, name the production change that would make it fail.
- Assert on real behavior, never on mock behavior.
- Keep test-only code in test utilities, out of production classes.
- Understand a dependency's side effects before you mock it.

## Completion checklist

Mark work complete only when you can tick every box.

For each test:
- [ ] You saw it fail before its code existed.
- [ ] It failed because the feature was missing, not because of a typo.
- [ ] The code you wrote for it was the least that turned it green.
- [ ] It runs real code, and any mock in it was unavoidable.

For the change as a whole:
- [ ] Each new function or method has a test.
- [ ] Edge cases and error paths have tests.
- [ ] Run 2 is green, apart from the tests that the table told you to leave alone, and its output holds no other error or warning. A run 2 in CI that has not finished is reported as open.

A box you cannot tick means the cycle never ran. Start the work again from RED.

## When you are stuck

Begin at the assertion. Write the call you wish the API offered, then assert on its result. Still blocked? Ask your human partner.

Once a draft exists, read it as a design review:
- It needs a mock for every collaborator. The code is too coupled, so inject its dependencies.
- It is complicated. The design is complicated, so make the interface simpler.
- Its setup runs long. Move the setup into helpers. If it stays long, simplify the design.
