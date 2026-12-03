# shellcheck shell=bash
# Adaptacyjna: tylko na flavorze wlb-histologia sprawdza RStudio Server (rola rstudio, #108);
# współdzielone aplikacje biurowe (Calc + jamovi z roli office_apps) sprawdza 48-office-apps.sh,
# a lekkość bazy (brak pulpitu/GUI na wlb-general) pilnuje 40-pulpit.sh.
if grep -qx "WLB_IMAGE_NAME=wlb-histologia" /etc/wlb/image-release 2>/dev/null; then
  echo "== Stos histologii: RStudio (#108) =="

  # --- RStudio Server (statystyka z GUI w przeglądarce) — jak na wlb-memory (#108) ---
  # Serwer zainstalowany, ale SAMODZIELNA usługa wyłączona: dostęp tylko przez hub (konta TLJH nie mają
  # haseł PAM, więc osobny port z logowaniem PAM nie zadziała — i nie chcemy drugiej bramy uwierzytelniania).
  expect_ok "RStudio Server zainstalowany (rserver, #108)" test -x /usr/lib/rstudio-server/bin/rserver
  expect_fail "Samodzielna usługa rstudio-server WYŁĄCZONA — dostęp tylko przez hub (#108)" \
    systemctl is-enabled rstudio-server
  expect_ok "jupyter-rsession-proxy w środowisku TLJH — launcher RStudio w JupyterLab (#108)" \
    /opt/tljh/user/bin/python -c "import jupyter_rsession_proxy"
fi
