import os
import sys
import subprocess


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    venv_python = os.path.join(
        repo_root,
        ".venv",
        "Scripts" if os.name == "nt" else "bin",
        "python.exe" if os.name == "nt" else "python",
    )
    python_bin = venv_python if os.path.isfile(venv_python) else sys.executable

    cmd = [python_bin, "-m", "pytest", "-m", "not slow and not gpu"]
    # Pass along any extra arguments if provided
    if len(sys.argv) > 1:
        cmd.extend(sys.argv[1:])

    result = subprocess.run(cmd, cwd=repo_root)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
