import sys

from .cup_handle import main

if sys.argv[1:2] == ["consolidation"]:
    from .consolidation import main

    sys.exit(main(sys.argv[2:]))

sys.exit(main())
