PYTHON ?= /usr/bin/python3
# Install to Fedora system locations. DESTDIR supports packaging without root.
PYTHON_LIB := $(shell $(PYTHON) -c 'import sysconfig; print(sysconfig.get_path("purelib", vars={"base":"/usr", "platbase":"/usr"}))')
PACKAGE := $(DESTDIR)$(PYTHON_LIB)/wwan_x1
SHARE := $(DESTDIR)/usr/share

.PHONY: install test
install:
	install -d $(PACKAGE)/ui
	install -m 644 src/wwan_x1/*.py $(PACKAGE)/
	install -m 644 src/wwan_x1/ui/*.py $(PACKAGE)/ui/
	install -Dm 755 bin/wwan-x1 $(DESTDIR)/usr/bin/wwan-x1
	install -Dm 644 data/systemd/wwan-x1.service $(DESTDIR)/usr/lib/systemd/system/wwan-x1.service
	install -d $(DESTDIR)/usr/lib/systemd/user
	install -m 644 data/systemd/wwan-x1-notify.* $(DESTDIR)/usr/lib/systemd/user/
	install -Dm 644 data/dbus/org.wwan.X1.Collector1.service $(SHARE)/dbus-1/system-services/org.wwan.X1.Collector1.service
	install -Dm 644 data/dbus/org.wwan.X1.Collector1.conf $(SHARE)/dbus-1/system.d/org.wwan.X1.Collector1.conf
	install -Dm 644 data/polkit/org.wwan.x1.policy $(SHARE)/polkit-1/actions/org.wwan.x1.policy
	install -Dm 644 data/applications/org.wwan.X1.desktop $(SHARE)/applications/org.wwan.X1.desktop

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v
