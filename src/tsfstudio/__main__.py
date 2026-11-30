import sys

from .cli import main

# The guard is REQUIRED: on Windows, multiprocessing with 'spawn' re-imports the main module; without the guard every
# worker would run the command line again.
if __name__ == "__main__":
    sys.exit(main())
