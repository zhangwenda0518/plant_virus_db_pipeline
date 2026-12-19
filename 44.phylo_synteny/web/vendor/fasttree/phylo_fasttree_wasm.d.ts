/* tslint:disable */
/* eslint-disable */
/**
 * wasm-bindgen: `buildTree(fasta, args) -> newick`.
 */
export function buildTree(fasta: string, args: any[]): string;
/**
 * wasm-bindgen convenience wrapper for nucleotide alignments.
 */
export function buildTreeNT(fasta: string): string;
/**
 * wasm-bindgen convenience wrapper for protein alignments.
 */
export function buildTreeProtein(fasta: string): string;
/**
 * Upstream FastTree version embedded in this crate.
 */
export function fastTreeVersion(): string;
/**
 * Floating-point precision of this build: "single" (FastTree's default) or
 * "double" (built with `--features double`, i.e. FastTree's -DUSE_DOUBLE).
 */
export function fastTreePrecision(): string;

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
  readonly memory: WebAssembly.Memory;
  readonly strlen: (a: number) => number;
  readonly free: (a: number) => void;
  readonly buildTree: (a: number, b: number, c: number, d: number, e: number) => void;
  readonly buildTreeNT: (a: number, b: number, c: number) => void;
  readonly buildTreeProtein: (a: number, b: number, c: number) => void;
  readonly calloc: (a: number, b: number) => number;
  readonly exp: (a: number) => number;
  readonly fabs: (a: number) => number;
  readonly fastTreePrecision: (a: number) => void;
  readonly fastTreeVersion: (a: number) => void;
  readonly ft_clear_error: () => void;
  readonly ft_exit_hook: (a: number) => void;
  readonly ft_fmt_f64: (a: number, b: number, c: number, d: number, e: number) => void;
  readonly ft_last_error: () => number;
  readonly ft_reset_alloc: () => void;
  readonly log: (a: number) => number;
  readonly malloc: (a: number) => number;
  readonly realloc: (a: number, b: number) => number;
  readonly sqrt: (a: number) => number;
  readonly strcat: (a: number, b: number) => number;
  readonly strchr: (a: number, b: number) => number;
  readonly strcmp: (a: number, b: number) => number;
  readonly strcpy: (a: number, b: number) => number;
  readonly strncmp: (a: number, b: number, c: number) => number;
  readonly strncpy: (a: number, b: number, c: number) => number;
  readonly __wbindgen_export_0: (a: number, b: number) => number;
  readonly __wbindgen_export_1: (a: number, b: number, c: number, d: number) => number;
  readonly __wbindgen_add_to_stack_pointer: (a: number) => number;
  readonly __wbindgen_export_2: (a: number, b: number, c: number) => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;
/**
* Instantiates the given `module`, which can either be bytes or
* a precompiled `WebAssembly.Module`.
*
* @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
*
* @returns {InitOutput}
*/
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
* If `module_or_path` is {RequestInfo} or {URL}, makes a request and
* for everything else, calls `WebAssembly.instantiate` directly.
*
* @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
*
* @returns {Promise<InitOutput>}
*/
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
