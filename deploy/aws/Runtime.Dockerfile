ARG SOURCE_IMAGE
FROM ${SOURCE_IMAGE} AS source
FROM source AS files
USER root
RUN python - <<'PY'
import os, shutil, subprocess
from pathlib import Path
assert 'VERSION_CODENAME=trixie' in Path('/etc/os-release').read_text()
root=Path('/runtime')
root.mkdir()
packages=set('base-files bash dash coreutils grep sed findutils diffutils libc-bin ca-certificates openssl tzdata netbase debianutils'.split())
status=Path('/var/lib/dpkg/status').read_text().strip().split('\n\n')
records={r.splitlines()[0].split(': ')[1]:r for r in status if 'Status: install ok installed' in r}
packages.update(p for p in records if p.startswith(('lib','zlib')) and not p.startswith(('libperl','libmount','libblkid','libuuid','libsmartcols','libsasl','libldap','libcurl','libfdisk','liblastlog')))
packages.update(['libuuid1'])
missing=packages-records.keys()
assert not missing,missing
for folder in ['bin','lib','lib64','sbin']:
 if Path('/'+folder).is_symlink():(root/folder).symlink_to(os.readlink('/'+folder))
for pkg in sorted(packages):
 for line in subprocess.check_output(['dpkg-query','-L',pkg],text=True).splitlines():
  if not line.startswith('/') or line.startswith(('/usr/share/man/','/usr/share/locale/')):continue
  src=Path(line)
  if not (src.is_symlink() or src.is_file()):continue
  dst=root/line[1:]
  dst.parent.mkdir(parents=True,exist_ok=True)
  if not os.path.lexists(dst):shutil.copy2(src,dst,follow_symlinks=False)
for spec in ['/etc/passwd','/etc/group','/etc/nsswitch.conf','/etc/ssl/certs/ca-certificates.crt','/etc/os-release','/etc/ld.so.cache']:
 dst=root/spec[1:]
 dst.parent.mkdir(parents=True,exist_ok=True)
 if not dst.is_symlink():shutil.copy2(spec,dst)
(root/'var/lib/dpkg').mkdir(parents=True,exist_ok=True)
(root/'var/lib/dpkg/status').write_text(''.join(records[p]+'\n\n' for p in sorted(packages)))
(root/'tmp').mkdir(exist_ok=True)
(root/'tmp').chmod(0o1777)
PY
FROM scratch
COPY --from=files /runtime/ /
COPY --from=source /usr/local/ /usr/local/
COPY --from=source /home/quenya/ /home/quenya/
COPY --from=source /app/ /app/
COPY --from=source /cache/ /cache/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 QUENYA_AUTO_MIGRATE=0 HF_HOME=/cache/hf TMPDIR=/cache/tmp HOME=/home/quenya PATH=/home/quenya/.local/bin:/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8
USER 10001:10001
WORKDIR /app/backend
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","2","--proxy-headers"]
