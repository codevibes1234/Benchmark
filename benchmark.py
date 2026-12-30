#!/usr/bin/env python3
import argparse
import csv
import subprocess
import tempfile
from pathlib import Path

NOPS = {
    1: "0x90",
    2: "0x66, 0x90",
    3: "0x0f, 0x1f, 0x00",
    4: "0x0f, 0x1f, 0x40, 0x00",
    5: "0x0f, 0x1f, 0x44, 0x00, 0x00",
    6: "0x66, 0x0f, 0x1f, 0x44, 0x00, 0x00",
    7: "0x0f, 0x1f, 0x80, 0x00, 0x00, 0x00, 0x00",
    8: "0x0f, 0x1f, 0x84, 0x00, 0x00, 0x00, 0x00, 0x00",
    9: "0x66, 0x0f, 0x1f, 0x84, 0x00, 0x00, 0x00, 0x00, 0x00",
}

def make_nop_body(size: int) -> str:
    q, r = divmod(size, 9)
    lines = []
    if q:
        lines.append(f".rept {q}\n .byte {NOPS[9]}\n .endr")
    if r:
        lines.append(f".byte {NOPS[r]}")
    return "\n".join(lines)

def make_jmp_body(size: int) -> str:
    if size <= 128:
        disp = size - 2
        return f".byte 0xeb, {disp}\n .space {disp}, 0x90"
    else:
        disp = size - 5
        return f".byte 0xe9\n .long {disp}\n .space {disp}, 0x90"

def make_asm(body: str, iters: int) -> str:
    return f""".global _start
.text
_start:
    mov ${iters}, %rcx

.p2align 6
.Lloop:
{body}
    dec %rcx
    jnz .Lloop

    mov $60, %rax
    xor %rdi, %rdi
    syscall
"""

def measure_cycles(asm_src: str, tmpdir: Path, core: int, repeats: int) -> float:
    src = tmpdir / "bench.S"
    exe = tmpdir / "bench"
    src.write_text(asm_src)

    subprocess.run(
        ["gcc", "-nostdlib", "-no-pie", str(src), "-o", str(exe)],
        check=True,
    )

    proc = subprocess.run(
        [
            "taskset", "-c", str(core),
            "perf", "stat", "-x,", "-r", str(repeats),
            "-e", "cycles",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    for line in proc.stderr.splitlines():
        parts = line.split(",")
        if len(parts) >= 3 and parts[2].strip().startswith("cycles"):
            return float(parts[0].strip())
    return float("nan")

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iters", type=int, default=200_000_000, help="Loop iterations")
    parser.add_argument("--repeats", type=int, default=3, help="perf stat repeat count")
    parser.add_argument("--core", type=int, default=0, help="CPU core to pin to")
    parser.add_argument("--out", default="results.csv", help="Output CSV path")
    args = parser.parse_args()

    rows = []
    with tempfile.TemporaryDirectory() as td:
        tmpdir = Path(td)
        for size in range(3, 257):
            q, r = divmod(size, 9)
            num_nops = q + (1 if r else 0)

            nop_cyc = measure_cycles(
                make_asm(make_nop_body(size), args.iters), tmpdir, args.core, args.repeats
            )
            jmp_cyc = measure_cycles(
                make_asm(make_jmp_body(size), args.iters), tmpdir, args.core, args.repeats
            )

            nop_cpi = nop_cyc / args.iters
            jmp_cpi = jmp_cyc / args.iters
            diff = jmp_cpi - nop_cpi

            rows.append({
                "size": size,
                "num_nops": num_nops,
                "nop_cycles_per_iter": round(nop_cpi, 4),
                "jmp_cycles_per_iter": round(jmp_cpi, 4),
                "diff_jmp_minus_nop": round(diff, 4),
            })

    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {args.out}")

if __name__ == "__main__":
    main()
