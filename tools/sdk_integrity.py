# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Detached download instructions and SDK inventory readers (no producer tool probes)."""


def files() -> dict[str, bytes]:
    return {'VERIFY.md': _GUIDE.encode(), 'verify.sh': _SHELL.encode(), 'verify.ps1': _POWERSHELL.encode()}


def overview(version: str, suffix: str) -> str:
    from release_packages import asset_names, companions

    archives, _, _ = asset_names(version, tested=False, suffix=suffix)
    framework, sums = companions(version, suffix)
    return (_DOWNLOAD.replace('@ARCHIVE@', archives['native']).replace('@SUMS@', sums)
            .replace('@FRAMEWORK@', framework).replace('@SUFFIX@', suffix))


_DOWNLOAD = r'''## Verify before extraction

Use trusted instructions. Work in a private folder with no concurrent changes.
Obtain the original `@SUMS@` independently through a trusted channel,
**or** authenticate that exact list with a detached OpenSSH signature. Builds
are unsigned by default. A hash from the same untrusted server is not proof
of origin. Check the expected release and verdict; integrity grants no rights.

For a signature, use OpenSSH 8.2+ and set `sig` below to the signature path.
Independently confirm the authorized public key fingerprint (`ssh-keygen -lf release.pub`).
Outside downloads put just `barry-release ssh-ed25519 BASE64_PUBLIC_KEY` in the
protected `allowed_signers` file indicated below, substituting the pinned key.
Never take the key from the signature. Leave `sig` empty **only** for an
already authenticated list. Stop on any error; never retry unsigned.

Run **one whole block** in the downloads folder. Change `archive` to the exact
basename of your single SDK or `@FRAMEWORK@`; no other downloads are needed.
The destination must not exist, even for another snapshot of the same version.
Set `dest` to the empty string for verification only (including graphical use).

### macOS or Linux

Use a POSIX shell, awk, `sha256sum` or `shasum`, and tar plus `zstd` for an SDK
(allow room for the intermediate tar), or `unzip` for the framework.

```sh
(
set -eu
export LC_ALL=C
archive='@ARCHIVE@'
sums='@SUMS@'
sig=''
dest='Barry SDK'
case "$archive" in
  *[!A-Za-z0-9_.-]*|-*) echo 'Use the exact download basename' >&2; exit 1 ;;
esac
for file in "$sums" "$archive"; do
  [ -f "$file" ] && [ ! -L "$file" ] || { echo "Expected regular file: $file" >&2; exit 1; }
done
if [ -n "$sig" ]; then
  ssh-keygen -Y verify -f /trusted/allowed_signers -I barry-release -n barry-downloads -s "$sig" < "$sums" ||
    { echo "Signature verification failed for $sums; do not extract" >&2; exit 1; }
fi
expected=$(awk -v wanted="$archive" '
  length($1) != 64 || $1 !~ /^[0-9a-f]+$/ || $2 !~ /^[A-Za-z0-9][A-Za-z0-9_.-]*$/ ||
    $0 != $1 "  " $2 || seen[$2]++ { bad=1 }
  $2 == wanted { digest=$1 }
  END { if (bad || length(digest) != 64) exit 1; print digest }
' "$sums") || { echo "Missing, malformed or duplicate checksum for $archive" >&2; exit 1; }
if command -v sha256sum >/dev/null; then actual=$(sha256sum < "$archive")
else actual=$(shasum -a 256 < "$archive"); fi
[ "${actual%% *}" = "$expected" ] || { echo "Wrong SHA-256: $archive" >&2; exit 1; }
echo "Verified $archive"
[ -n "$dest" ] || exit 0
mkdir -m 700 "$dest"
case "$archive" in
  *.tar.zst) zstd -d "$archive" -o "$dest/sdk.tar"
             tar -xpkf "$dest/sdk.tar" -C "$dest"
             rm "$dest/sdk.tar" ;;
  *.zip) unzip -n "$archive" -d "$dest" ;;
  *) echo 'Select an SDK or framework' >&2; exit 1 ;;
esac
)
```

### Windows

Use PowerShell 7.4+ and 7-Zip 24.09+ (`7z.exe` on PATH). To also create
an ordinary **local Windows ZIP** of an SDK set `makeZip` to `$true`. This
checks the original tree and a fresh round trip, including hidden files and
empty directories. Do not use `Compress-Archive` (it can omit hidden files).
The ZIP is not signed, not a publisher artifact, not a POSIX mode-preserving
transport and never a replacement for checking the original download.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $archive = '@ARCHIVE@'
    $sums = '@SUMS@'
    $sig = ''
    $dest = 'Barry SDK'
    $makeZip = $false
    if ($archive -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_.-]*\z') { throw 'Use the exact download basename' }
    foreach ($file in $sums, $archive) {
        $item = Get-Item -Force -LiteralPath $file
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected regular file: $file"
        }
    }
    $list = [IO.File]::ReadAllBytes((Join-Path $PWD $sums))
    if ($sig) {
        $start = [Diagnostics.ProcessStartInfo]::new('ssh-keygen.exe')
        $start.WorkingDirectory = $PWD.ProviderPath
        $start.UseShellExecute = $false
        $start.RedirectStandardInput = $true
        foreach ($arg in '-Y','verify','-f','C:\trusted\allowed_signers','-I','barry-release','-n','barry-downloads','-s',$sig) {
            $start.ArgumentList.Add($arg)
        }
        $process = [Diagnostics.Process]::Start($start)
        $process.StandardInput.BaseStream.Write($list, 0, $list.Length)
        $process.StandardInput.Close()
        $process.WaitForExit()
        if ($process.ExitCode) { throw 'Checksum signature rejected' }
    }
    $rows = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    foreach ($row in ([Text.Encoding]::ASCII.GetString($list) -replace '\n\z','') -split '\n') {
        if ($row -cnotmatch '^([a-f0-9]{64})  ([A-Za-z0-9][A-Za-z0-9_.-]*)$') { throw 'Invalid checksum row' }
        if (!$rows.TryAdd($Matches[2], $Matches[1])) { throw "Duplicate checksum: $($Matches[2])" }
    }
    if (!$rows.ContainsKey($archive)) { throw "Missing checksum: $archive" }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $rows[$archive]) { throw "Wrong SHA-256: $archive" }
    "Verified $archive"
    if (!$dest) { return }
    $out = (New-Item -ItemType Directory -Path $dest).FullName
    if ($archive -ceq '@FRAMEWORK@') {
        7z.exe x $archive "-o$out"
        if ($LASTEXITCODE) { throw 'Framework extraction failed' }
        return
    }
    if (!$archive.EndsWith('.tar.zst')) { throw 'Select an SDK or framework' }
    7z.exe x $archive "-o$out"
    if ($LASTEXITCODE) { throw 'Zstandard extraction failed' }
    $tar = Join-Path $out ($archive -creplace '\.zst$', '')
    7z.exe x $tar "-o$out"
    if ($LASTEXITCODE) { throw 'Tar extraction failed' }
    Remove-Item -LiteralPath $tar
    if ($makeZip) {
        $folder = $archive.Substring(0, $archive.Length - '@SUFFIX@.tar.zst'.Length)
        $root = Join-Path $out $folder
        $verify = Join-Path $root 'verify.ps1'
        & $verify
        $zip = Join-Path $out "$folder.local.zip"
        [IO.Compression.ZipFile]::CreateFromDirectory($root, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
        $check = (New-Item -ItemType Directory -Path (Join-Path $out 'ZIP check')).FullName
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $check)
        & $verify (Join-Path $check $folder)
        "Verified local ZIP round trip: $zip"
    }
}
```

**Graphical extraction after verification:** in 7-Zip 24.09+ extract the
`.zst` into a newly created empty folder. Open its `.tar`, select the whole
versioned folder and extract with full paths into another new empty folder.
For the framework extract the ZIP once. Never merge, overwrite or skip files;
cancel on a conflict. On Unix use a mode-preserving extractor such as the
shell block above. Discard incomplete output and choose a new destination.

Inside an SDK open the versioned folder (no snapshot suffix). Before building,
see `VERIFY.md` for optional inventory checks using `sh verify.sh`,
`pwsh -NoProfile -File ./verify.ps1` or `python3 -I -B verify.py`. Start with
`README.md` and keep the license and third-party notices. The separate SwiftPM
ZIP has no SDK inventory or scripts; verify the ZIP itself as above.'''


_GUIDE = '''# Check the fresh SDK

**First authenticate the checksum list and verify the original download**
as described in the distribution overview. Do not execute anything from an
unverified archive. Extract the whole directory with permissions intact into
a private, fresh destination. Keep the download and reference copy unchanged.

Before building, installing, opening an IDE or generating any files, run **one**
command from that freshly authenticated versioned folder:

- macOS/Linux: `sh verify.sh` (POSIX shell and Perl 5.16+ with core JSON::PP,
  Digest::SHA, Encode, Unicode::Normalize, File::Spec, File::Basename and Fcntl).
- Windows: `pwsh -NoProfile -File ./verify.ps1` (PowerShell 7.4+ / .NET 8+).
- Any host with Python 3.11+: `python3 -I -B verify.py` or on Windows
  `py -3 -I -B verify.py`. Python is optional for verification, not for Python
  SDKs or tools that explicitly require it.

Expect `Inventory matches` and a zero exit. This checks the versioned folder,
[MANIFEST.json](MANIFEST.json), every directory and regular file, byte lengths,
SHA-256 digests and POSIX modes (not on Windows). Links, junctions, missing or
extra entries, even hidden files and empty folders, are not allowed. The
manifest cannot vouch for itself; the authenticated archive covers it.

**To check an existing tree**, first repeat download verification and extract
an untouched reference into a new private destination. Run the verifier **from
the reference**, passing the other versioned root as its only argument:

```sh
sh verify.sh '/absolute/path to working copy/versioned-folder'
```

```powershell
pwsh -NoProfile -File ./verify.ps1 'C:\\working copy\\versioned-folder'
```

Replace `versioned-folder` with the original folder name. The Python invocation
accepts the same argument. The checker compares the other manifest against the
authenticated reference before using the inventory. Never run a working copy's
checker to establish trust in that copy. Keep both trees and their parents
private and stationary throughout. On failure stop, check the selected version
and extraction tool, and start from verified bytes in another fresh directory.
An inventory match does not authenticate a publisher, validate a test verdict
or confer redistribution rights. Continue with [README.md](README.md).
'''


_SHELL = r'''#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
set -eu
exec perl - "$(dirname "$0")" "$@" <<'PERL'
use v5.16;
use warnings;
use Digest::SHA;
use Encode qw(decode FB_CROAK LEAVE_SRC);
use Fcntl ':mode';
use File::Basename qw(basename);
use File::Spec;
use JSON::PP;
use Unicode::Normalize qw(NFD);

sub attributes {
    my ($path) = @_;
    my @s = lstat($path) or die "Cannot inspect $path: $!\n";
    die "Linked or special entry: $path\n" unless S_ISDIR($s[2]) || (S_ISREG($s[2]) && $s[3] == 1);
    return @s;
}

sub manifest {
    my ($root) = @_;
    my @dir = attributes($root);
    die "Expected SDK directory mode 755: $root\n" unless S_ISDIR($dir[2]) && S_IMODE($dir[2]) == 0755;
    my $path = "$root/MANIFEST.json";
    my @s = attributes($path);
    die "Expected regular manifest mode 644: $path\n" unless S_ISREG($s[2]) && S_IMODE($s[2]) == 0644;
    open my $fh, '<:raw', $path or die "$path: $!\n";
    local $/;
    return scalar <$fh>;
}

@ARGV <= 2 or die "Usage: sh verify.sh [versioned-folder]\n";
my $trusted = File::Spec->rel2abs(shift);
my $root = @ARGV ? File::Spec->rel2abs(shift) : $trusted;
my $raw = manifest($trusted);
die "MANIFEST.json differs from authenticated archive\n" if $trusted ne $root && manifest($root) ne $raw;
my $json = JSON::PP->new->ascii->canonical;
my $data = $json->decode($raw);
die "Malformed or duplicate manifest field\n" unless $json->encode($data) . "\n" eq $raw;
die "Wrong manifest or versioned folder: $root\n" unless $data->{schema_version} == 1
    && basename($root) eq "barry-$data->{package}-$data->{version}";
my $files = $data->{files};
die "Invalid SDK inventory\n" unless ref($files) eq 'HASH' && keys %$files;
my %aliases = ('manifest.json' => 1);

sub visit {
    my ($dir, $prefix) = @_;
    opendir my $dh, $dir or die "$dir: $!\n";
    while (1) {
        $! = 0;
        my $leaf = readdir($dh);
        if (!defined $leaf) { die "$dir: $!\n" if $!; last }
        next if $leaf eq '.' || $leaf eq '..';
        my $path = "$dir/$leaf";
        my $part = decode('UTF-8', $leaf, FB_CROAK | LEAVE_SRC);
        my $name = $prefix . $part;
        next if $name eq 'MANIFEST.json';
        my $expected = delete $files->{$name} or die "Extra entry: $path\n";
        die "Unsafe or aliased entry: $path\n" if $aliases{fc(NFD($name))}++
            || $part =~ /[\\:*?"<>|\x00-\x1f\x7f]|[. ]\z|\A\.git\z/i
            || $part =~ /\A(?:aux|con|nul|prn|conin\$|conout\$|(?:com|lpt)[1-9\x{b9}\x{b2}\x{b3}])\s*(?:\.|\z)/i;
        my @s = attributes($path);
        my $fact = {kind => 'dir', mode => S_IMODE($s[2])};
        if (S_ISREG($s[2])) {
            open my $fh, '<:raw', $path or die "$path: $!\n";
            $fact->{kind} = 'file';
            $fact->{size} = $s[7];
            $fact->{sha256} = Digest::SHA->new(256)->addfile($fh)->hexdigest;
        }
        die "Changed entry: $path\n" unless $json->encode($fact) eq $json->encode($expected);
        visit($path, "$name/") if S_ISDIR($s[2]);
    }
    closedir $dh or die "$dir: $!\n";
}
visit($root, '');
die "Missing entry: " . (keys %$files)[0] . "\n" if keys %$files;
print "Inventory matches: $data->{package} $data->{version}, suite status: $data->{status}\n";
PERL
'''


_POWERSHELL = r'''#Requires -Version 7.4
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
param([string] $Root = $PSScriptRoot)
$ErrorActionPreference = 'Stop'

function Get-RegularEntry([string] $Path) {
    $entry = Get-Item -Force -LiteralPath $Path
    if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $entry.LinkType) {
        throw "Linked entry: $Path"
    }
    return $entry
}

function Get-Manifest([string] $Directory) {
    $dir = Get-RegularEntry $Directory
    if (!$dir.PSIsContainer) { throw "Expected SDK directory: $Directory" }
    $file = Get-RegularEntry (Join-Path $dir.FullName 'MANIFEST.json')
    if ($file.PSIsContainer) { throw 'Expected regular MANIFEST.json' }
    return $file
}

function Read-Inventory([IO.DirectoryInfo] $Directory, [string] $Prefix) {
    foreach ($child in $Directory.EnumerateFileSystemInfos()) {
        $name = $Prefix + $child.Name
        if ($name.Equals('MANIFEST.json', [StringComparison]::Ordinal)) { continue }
        if (!$files.ContainsKey($name)) { throw "Extra entry: $name" }
        if (!$aliases.Add($name.Normalize()) -or $child.Name -eq '.git' -or
            $child.Name -match '[\\:*?"<>|\x00-\x1f\x7f]|[. ]$|^(aux|con|nul|prn|conin\$|conout\$|(com|lpt)[1-9¹²³])\s*(\.|$)') {
            throw "Unsafe or aliased entry: $name"
        }
        $item = Get-RegularEntry $child.FullName
        $record = $files[$name]
        [void] $files.Remove($name)
        $kind = $record.GetProperty('kind').GetString()
        $mode = $record.GetProperty('mode').GetInt32()
        if ($mode -lt 0 -or $mode -gt 511) { throw "Invalid mode: $name" }
        $fields = @($record.EnumerateObject()).Count
        if ($item.PSIsContainer) {
            if ($kind -cne 'dir' -or $fields -ne 2) { throw "Expected directory: $name" }
            Read-Inventory $item ($name + '/')
        } elseif ($kind -cne 'file' -or $fields -ne 4 -or $item.Length -ne $record.GetProperty('size').GetInt64() -or
                (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant() -cne $record.GetProperty('sha256').GetString()) {
            throw "Changed entry: $name"
        }
    }
}

if ($args.Count -or !$Root) { throw 'Usage: verify.ps1 [versioned-folder]' }
$Root = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($Root, $PWD.ProviderPath))
$trusted = Get-Manifest $PSScriptRoot
$manifest = Get-Manifest $Root
if (!$Root.Equals($PSScriptRoot, [StringComparison]::Ordinal) -and
        (Get-FileHash -LiteralPath $manifest.FullName).Hash -ne (Get-FileHash -LiteralPath $trusted.FullName).Hash) {
    throw 'MANIFEST.json differs from authenticated archive'
}
$document = [Text.Json.JsonDocument]::Parse([IO.File]::ReadAllText($trusted.FullName))
try {
    $data = $document.RootElement
    $keys = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($field in $data.EnumerateObject()) {
        if (!$keys.Add($field.Name)) { throw "Duplicate manifest field: $($field.Name)" }
    }
    $package = $data.GetProperty('package').GetString()
    $version = $data.GetProperty('version').GetString()
    $status = $data.GetProperty('status').GetString()
    if ($data.GetProperty('schema_version').GetInt32() -ne 1 -or
            ![IO.Path]::GetFileName($Root).Equals("barry-$package-$version", [StringComparison]::Ordinal)) {
        throw "Wrong manifest or versioned folder: $Root"
    }
    $files = [Collections.Generic.Dictionary[string,Text.Json.JsonElement]]::new([StringComparer]::Ordinal)
    foreach ($member in $data.GetProperty('files').EnumerateObject()) {
        if (!$files.TryAdd($member.Name, $member.Value)) { throw "Duplicate entry: $($member.Name)" }
    }
    if (!$files.Count) { throw 'Empty inventory' }
    $aliases = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    [void] $aliases.Add('MANIFEST.json')
    Read-Inventory $manifest.Directory ''
    if ($files.Count) { throw "Missing entry: $(@($files.Keys)[0])" }
    "Inventory matches: $package $version, suite status: $status. Windows does not check POSIX modes."
} finally { $document.Dispose() }
'''
