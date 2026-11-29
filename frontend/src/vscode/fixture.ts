/** A small repository for the spike: what the snapshot and the workspace file systems start with. */
export const FIXTURE_FILES: Record<string, string> = {
  "architecture.codespy-report": "{}\n",
  "README.md": "# Demo repository\n\nA tiny project the spike opens through VS Code's own explorer.\n",
  "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
  "backend/app/auth.py":
    '"""Session expiry rules."""\n\n\ndef is_expired(now, exp):\n    return now > exp\n\n\ndef too_old(age, limit):\n    return age > limit\n',
  "backend/app/tokens.py":
    '"""Token lifetimes."""\n\n\ndef lifetime(base):\n    ttl = base - 1\n    return ttl\n',
  "backend/tests/test_auth.py":
    "from backend.app.auth import is_expired\n\n\ndef test_expiry_includes_the_boundary():\n    assert is_expired(10, 10)\n",
  "src/index.ts": "export function greet(name: string): string {\n  return `hello, ${name}`;\n}\n",
};
