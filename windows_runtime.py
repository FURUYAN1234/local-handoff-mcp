"""Build the isolated Python command used by Windows clients."""
import sys


# The embeddable interpreter does not add the script directory to sys.path.
RUN_SCRIPT = (
    "import os,runpy,sys;"
    "sys.argv=sys.argv[1:];"
    "sys.path.insert(0,os.path.dirname(os.path.abspath(sys.argv[0])));"
    "runpy.run_path(sys.argv[0],run_name='__main__')"
)


def windows_python_command(script):
    return [sys.executable, "-B", "-c", RUN_SCRIPT, str(script)]
