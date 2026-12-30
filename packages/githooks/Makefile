# Standard GNU Coding Standards installation variables.
# DESTDIR is universally used by RPM (%make_install) and Debian
# (dh_auto_install) to prepend a staging root directory during builds.
DESTDIR ?=
PREFIX ?= /usr
LIBDIR ?= $(PREFIX)/lib
SYSCONFDIR ?= /etc

HOOKS_INSTALL_DIR = $(DESTDIR)$(LIBDIR)/obs-flow/githooks
CONFIG_INSTALL_DIR = $(DESTDIR)$(SYSCONFDIR)/obs-flow/githooks
PYTHON ?= python3
SITELIB ?= $(shell $(PYTHON) -c "import sysconfig; print(sysconfig.get_path('purelib'))" 2>/dev/null || echo $(PREFIX)/lib/python3/dist-packages)
PYTHON_INSTALL_DIR = $(DESTDIR)$(SITELIB)/oflow_git

install:
	install -D -m 0755 src/pre-receive \
		$(HOOKS_INSTALL_DIR)/pre-receive
	install -D -m 0644 pre-receive.patterns \
		$(CONFIG_INSTALL_DIR)/pre-receive.patterns
	install -d $(PYTHON_INSTALL_DIR)
	install -m 0644 src/oflow_git/__init__.py \
		$(PYTHON_INSTALL_DIR)/__init__.py

test_full:
	GIT_CONFIG_GLOBAL=/dev/null \
		python3 -m unittest discover -s tests -v

test_fast:
	GIT_CONFIG_GLOBAL=/dev/null \
		python3 -m unittest discover -s tests -p 'test_fast*.py' -v

test_stress:
	GIT_CONFIG_GLOBAL=/dev/null \
		python3 -m unittest discover -s tests -p 'test_stress*.py' -v

test_unit:
	python3 -m unittest discover -s tests -p 'test_config*.py' -v

# Alias supporting typo in prompt
test_stess: test_stress

test: test_full

.PHONY: install test test_full test_fast test_stress test_stess test_unit
