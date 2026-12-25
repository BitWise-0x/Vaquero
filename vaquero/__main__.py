import sys

if "--self-test" in sys.argv:
    from vaquero.selftest import run

    sys.exit(run())

if sys.argv[1:2] == ["--convert"]:
    from vaquero.convert import run as convert

    sys.exit(convert(sys.argv[2:]))

from vaquero.app import main

main()
