"""샌드박스 홈에 로그인하거나 로그인 상태를 확인한다.

실행: python3 login.py <엔진>
      python3 login.py <엔진> --status
"""

import shutil
import subprocess
import sys

import engines


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    try:
        engine = engines.get(sys.argv[1])
    except engines.EngineError as error:
        print(error)
        return
    command = engine.status if "--status" in sys.argv else engine.login
    executable = shutil.which(command[0])
    if executable is None:
        print(f"{command[0]}를 찾지 못했습니다.")
        return
    subprocess.run([executable, *command[1:]], env=engine.sandbox_env())


if __name__ == "__main__":
    main()
