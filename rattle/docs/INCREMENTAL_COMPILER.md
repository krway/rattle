# A first walkthrough of the incremental compiler

Start with the small [`max` implementation](../tests/programs/separate/a/src/lib.rt). Its result contract points at [`larger` in the specification](../tests/programs/separate/a/specs/Lib.antt); the [proof](../tests/programs/separate/a/proofs/Lib.antt) uses the two branches of the comparison. That gives you one implementation, one contract, and one proof to follow without reading a whole crate.

## Follow an edit through the compiler

1. **Parse the declaration.** [The syntax crate](../compiler/syntax/src/lib.rt) separates `parse_file` from `parse_body`. The first pass reads the items and skips the function bodies; a pass that needs a body can parse it separately.
2. **Ask for compiler results.** [The driver](../compiler/driver/src/lib.rt) holds crate state in a `Session` and runs compilation passes as queries. [Its query keys](../compiler/driver/src/query.rt) include `Text`, `Mir`, and `Code` for batches, with `Layout` and `Header` keyed by item. A batch is not necessarily one function.
3. **Track dependencies.** [The query reader](../compiler/engine/src/reader.rt) records successful `get` calls. A missing or stale dependency can yield `Pending`, letting the engine build the dependency before retrying. `peek` alone does not record a dependency.
4. **Decide what must rerun.** [The update logic](../compiler/engine/src/update.rt) reuses a result when its recorded reads are unchanged. If it reruns a query and the result still counts as unchanged, downstream queries need not rerun for that dependency. This is the red-green algorithm.

## Try a body-only edit

In a disposable checkout, rewrite the body of `max` as `if y > x { y } else { x }` without changing its signature or contract. First predict which inputs and query results could change. Then inspect the query behavior to compare your prediction with what happens. The point is to distinguish a query that **ran** from one whose **result changed**. Do not assume an untouched signature means that every query is reused, or that a rewritten body will pass its existing handwritten proof.

For prerequisites, start with the [build guide](../README.md). The [engine's test target](../compiler/engine/BUILD.bazel) is declared as `//compiler/engine:engine_test` relative to the Rattle Bazel workspace. The engine's module comments distinguish clean-build consistency from behaviors such as avoiding unnecessary recomputation and handling cycles, which are tested rather than proved.
