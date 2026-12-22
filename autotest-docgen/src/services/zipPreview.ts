/**
 * services/zipPreview.ts
 * Reads the file NAMES of a ZIP in the browser (central directory only, nothing is decompressed, no library)
 * and works out which files of the previous version a full ZIP upload would delete.
 * It repeats the filter of the back end (FolderUploadView._extract_from_zip) so the list matches what the
 * back end will really keep. It is only a preview: the back end still decides when the upload is saved.
 */

// Same rules as core_ai/views/folder_upload.py
const IGNORED_PREFIXES = ['__MACOSX', '.', '__pycache__', '.git'];
const SUPPORTED_EXTENSIONS = ['.py', '.js', '.ts', '.tsx', '.java', '.cs', '.cpp', '.c', '.go', '.rb', '.php', '.kt', '.rs'];
const SUPPORT_FILE_NAMES = ['pyproject.toml', 'setup.cfg', 'pytest.ini', 'conftest.py'];

const extensionOf = (path: string): string => {
  const base = path.split('/').pop() ?? '';
  const i = base.lastIndexOf('.');
  return i > 0 ? base.slice(i).toLowerCase() : '';
};

/** is_support_file(): test config and requirements files that are kept even though they are not code */
const isSupportFile = (path: string): boolean => {
  const parts = path.replace(/\\/g, '/').toLowerCase().split('/');
  const name = parts[parts.length - 1];
  return (
    SUPPORT_FILE_NAMES.includes(name) ||
    (name.endsWith('.txt') && (name.startsWith('requirements') || parts.slice(0, -1).includes('requirements')))
  );
};

/** The entries the back end keeps from a ZIP (it keeps their paths exactly as they are in the ZIP). */
export const backendZipPaths = (entries: string[]): string[] =>
  entries.filter((entry) => {
    if (entry.endsWith('/') || IGNORED_PREFIXES.some((p) => entry.startsWith(p))) return false;
    return SUPPORTED_EXTENSIONS.includes(extensionOf(entry)) || isSupportFile(entry);
  });

const norm = (p: string) => p.replace(/\\/g, '/');

/** Paths of the previous version that are not in the upload, sorted. */
export const deletedByUpload = (previousPaths: string[], uploadedPaths: string[]): string[] => {
  const uploaded = new Set(uploadedPaths.map(norm));
  return Array.from(new Set(previousPaths.map(norm))).filter((p) => !uploaded.has(p)).sort();
};

// ── ZIP central directory ───────────────────────────────────────────────────
const CP437_HIGH =
  'ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒáíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u00a0';

/** Names without the UTF-8 flag are CP437 for Python's zipfile (the back end): do the same. */
const decodeName = (bytes: Uint8Array, utf8: boolean): string => {
  if (utf8) return new TextDecoder('utf-8').decode(bytes);
  let out = '';
  for (const b of bytes) out += b < 128 ? String.fromCharCode(b) : CP437_HIGH[b - 128];
  return out;
};

/**
 * Names of all entries of a ZIP, or null when they cannot be read (not a ZIP, ZIP64, damaged).
 * Callers treat null as "no preview": the upload then goes on and the back end has the last word.
 */
export const listZipEntries = async (file: Blob): Promise<string[] | null> => {
  try {
    const size = file.size;
    if (size < 22) return null;
    const tailSize = Math.min(size, 22 + 65535);
    const tail = new DataView(await file.slice(size - tailSize).arrayBuffer());

    let eocd = -1;
    for (let i = tail.byteLength - 22; i >= 0; i--) {
      if (tail.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) return null;

    const total = tail.getUint16(eocd + 10, true);
    const cdSize = tail.getUint32(eocd + 12, true);
    const cdOffset = tail.getUint32(eocd + 16, true);
    if (total === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) return null; // ZIP64
    if (cdOffset + cdSize > size) return null;

    const cd = new DataView(await file.slice(cdOffset, cdOffset + cdSize).arrayBuffer());
    const bytes = new Uint8Array(cd.buffer);
    const names: string[] = [];
    let p = 0;
    while (p + 46 <= cd.byteLength && cd.getUint32(p, true) === 0x02014b50) {
      const flags = cd.getUint16(p + 8, true);
      const nameLen = cd.getUint16(p + 28, true);
      const extraLen = cd.getUint16(p + 30, true);
      const commentLen = cd.getUint16(p + 32, true);
      names.push(decodeName(bytes.subarray(p + 46, p + 46 + nameLen), (flags & 0x0800) !== 0));
      p += 46 + nameLen + extraLen + commentLen;
    }
    return names.length === total ? names : null;
  } catch {
    return null;
  }
};