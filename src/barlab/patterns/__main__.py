import sys

from .cup_handle import main

if sys.argv[1:2] == ["flag-pennant"]:
    from .flag_pennant import main

    sys.exit(main(sys.argv[2:]))

if sys.argv[1:2] == ["consolidation"]:
    from .consolidation import main

    sys.exit(main(sys.argv[2:]))

if sys.argv[1:2] == ["double-top-bottom"]:
    from .double_top_bottom import main

    sys.exit(main(sys.argv[2:]))

sys.exit(main())
