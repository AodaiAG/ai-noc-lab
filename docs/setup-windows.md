# Running the lab on Windows (WSL2)

Containerlab runs inside WSL2. Containerlab publishes its own WSL distro with Docker
Engine and Containerlab set up; that is the path used here.

> On **Windows 10**, only container-based nodes work (that is all this lab uses).
> VM-based images such as Cisco IOSv need nested virtualization, which WSL2 offers
> on Windows 11 only. See [ADR 0001](adr/0001-lab-platform.md).

## 1. Update WSL

In PowerShell:

```powershell
wsl --update
wsl --version      # needs WSL 2.4.4 or newer
```

## 2. Install the Containerlab distro

1. Download the latest `.wsl` file from
   <https://github.com/srl-labs/WSL-Containerlab/releases/latest>.
2. Double-click it, or run:
   ```powershell
   wsl --install --from-file C:\path\to\the-downloaded-file.wsl
   ```
3. Start it from the Start menu ("Containerlab") or with `wsl -d Containerlab`.
   The project's README gives the default login as `clab` / `clab`; change it with `passwd`.

## 3. Keep Docker Desktop out of this distro

If Docker Desktop is installed, Containerlab must use the distro's own Docker Engine.
In Docker Desktop: **Settings → Resources → WSL integration** → turn integration
**off for "Containerlab"**. Your other distros can keep it.

Check inside the Containerlab distro:

```bash
docker info --format '{{.OperatingSystem}}'   # must NOT say "Docker Desktop"
containerlab version
```

## 4. Get the repo inside WSL

Keep the working copy in the distro's own filesystem, not under `/mnt/c`: it is much
faster there and file permissions behave.

```bash
git clone https://github.com/AodaiAG/ai-noc-lab.git ~/ai-noc-lab
cd ~/ai-noc-lab
code .            # VS Code with the WSL extension, optional
```

If `make` is missing: `sudo apt install -y make`.

## 5. Deploy and verify

```bash
make up       # first run builds the node image (a few minutes), then deploys
make smoke    # all checks should PASS
make down     # stop and remove the lab
```

## Resources

WSL2 takes half of the host's RAM by default, which is plenty for phases 1–3 (the
lab itself uses about 1 GB). If Zabbix plus the lab gets tight, cap or raise it in
`%UserProfile%\.wslconfig`:

```ini
[wsl2]
memory=12GB
```

Then run `wsl --shutdown` and start the distro again.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `permission denied` on the Docker socket | `sudo usermod -aG docker $USER`, then restart the distro (`wsl --terminate Containerlab`) |
| Containerlab says Docker isn't running, or containers appear in Docker Desktop | WSL integration is still on for this distro (step 3) |
| A node's `setup.sh` fails with `$'\r': command not found` | Files were saved with CRLF line endings. Re-clone inside WSL; `.gitattributes` forces LF |
