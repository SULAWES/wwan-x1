PYTHON ?= /usr/bin/python3
# Install to Fedora system locations. DESTDIR supports packaging without root.
PYTHON_LIB := $(shell $(PYTHON) -c 'import sysconfig; print(sysconfig.get_path("purelib", vars={"base":"/usr", "platbase":"/usr"}))')
PACKAGE := $(DESTDIR)$(PYTHON_LIB)/wwan_x1
SHARE := $(DESTDIR)/usr/share

.PHONY: install uninstall test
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

uninstall:
ifeq ($(strip $(DESTDIR)),)
	# systemctl stop returns 5 for a missing unit. Other stop errors abort uninstall.
	@set -e; \
	stop_unit() { unit=$$1; shift; systemctl "$$@" stop "$$unit" || test "$$?" -eq 5; }; \
	if test -n "$$SUDO_USER" && test -S "/run/user/$$SUDO_UID/bus"; then \
		set -- --user --machine="$$SUDO_USER@.host"; \
		stop_unit wwan-x1-notify.timer "$$@"; \
		stop_unit wwan-x1-notify.service "$$@"; \
		if test -f /usr/lib/systemd/user/wwan-x1-notify.timer; then systemctl "$$@" disable wwan-x1-notify.timer; fi; \
	fi; \
	stop_unit wwan-x1.service; \
	if test -f /usr/lib/systemd/system/wwan-x1.service; then systemctl disable wwan-x1.service; fi
endif
	$(RM) $(DESTDIR)/usr/bin/wwan-x1 $(DESTDIR)/usr/lib/systemd/system/wwan-x1.service
	$(RM) $(DESTDIR)/usr/lib/systemd/user/wwan-x1-notify.service $(DESTDIR)/usr/lib/systemd/user/wwan-x1-notify.timer
	$(RM) $(SHARE)/dbus-1/system-services/org.wwan.X1.Collector1.service $(SHARE)/dbus-1/system.d/org.wwan.X1.Collector1.conf
	$(RM) $(SHARE)/polkit-1/actions/org.wwan.x1.policy $(SHARE)/applications/org.wwan.X1.desktop
	$(RM) -r "$(PACKAGE)"
ifeq ($(strip $(DESTDIR)),)
	systemctl daemon-reload
	systemctl reload dbus.service
	@if test -n "$$SUDO_USER" && test -S "/run/user/$$SUDO_UID/bus"; then systemctl --user --machine="$$SUDO_USER@.host" daemon-reload; fi
endif

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

EXTENSION_UUID := wwan-x1@sulawes.github.io
EXTENSION_ZIP := dist/$(EXTENSION_UUID).shell-extension.zip
EXTENSION_DIR := $(or $(XDG_DATA_HOME),$(HOME)/.local/share)/gnome-shell/extensions/$(EXTENSION_UUID)

.PHONY: extension-install extension-uninstall extension-pack
extension-pack: $(EXTENSION_ZIP)

$(EXTENSION_ZIP): extension/metadata.json extension/extension.js extension/indicator.js extension/stylesheet.css
	mkdir -p dist
	gnome-extensions pack --force --extra-source=indicator.js --out-dir=dist extension

extension-install: $(EXTENSION_ZIP)
	gnome-extensions install --force "$(EXTENSION_ZIP)"

extension-uninstall:
	@if test -d "$(EXTENSION_DIR)"; then \
		if gnome-extensions info "$(EXTENSION_UUID)" >/dev/null 2>&1; then \
			gnome-extensions uninstall "$(EXTENSION_UUID)"; \
		else \
			$(RM) -r "$(EXTENSION_DIR)"; \
		fi; \
	fi
