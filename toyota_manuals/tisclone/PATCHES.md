# Changes to tis-clone (GPL-3.0, https://github.com/rootflags/tis-clone, commit cd4a8f1)

The scripts here are tis-clone's, unchanged except for these two Windows path fixes:

- build-index.py: front page links use "/" on Windows too (`relpath(...).replace(os.sep, "/")`).
- build-search.py: finds the site root in a toc path with Windows separators.

Everything else Windows needs (no sh, no /dev/tty, no subprocess calls to scripts) is done by
toyota_manuals/engine.py, which loads these scripts as modules and replaces those pieces at run time.
The shell scripts (tis-clone, dl-*.sh, tis-urlstripper.sh, tis-login.sh) are ported to Python in
toyota_manuals/job.py and toyota_manuals/login.py; they're kept here only for reference.
