// QR codes for invite links: byte mode, error correction level M, automatic
// version (1-40). Written from ISO/IEC 18004; no dependencies.
//   App.qr.matrix(text) -> { size, get(row, col) }   true = dark module
//   App.qr.svg(text, { size, margin, label })       -> <svg class="pg-qr">
// Colours come from the presentation attributes (white background, black
// modules) and may be overridden in CSS via .pg-qr-bg / .pg-qr-fg.
(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";

  // Level M, indexed by version (index 0 unused).
  const ECC_PER_BLOCK = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26,
    26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28];
  const NUM_BLOCKS = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18,
    20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49];
  const FORMAT_ECC_M = 0; // the two format bits for level M

  // Modules available for data and ECC codewords (everything but function patterns).
  const rawDataModules = (ver) => {
    let n = (16 * ver + 128) * ver + 64;
    if (ver >= 2) {
      const align = Math.floor(ver / 7) + 2;
      n -= (25 * align - 10) * align - 55;
      if (ver >= 7) n -= 36;
    }
    return n;
  };
  const dataCodewords = (ver) =>
    Math.floor(rawDataModules(ver) / 8) - ECC_PER_BLOCK[ver] * NUM_BLOCKS[ver];

  const byteCapacity = (ver) => dataCodewords(ver) - (ver <= 9 ? 2 : 3); // minus mode + count bits
  const MAX_BYTES = byteCapacity(40);

  // --- Reed-Solomon over GF(256), polynomial 0x11D -----------------------------
  const gfMul = (x, y) => {
    let z = 0;
    for (let i = 7; i >= 0; i--) {
      z = (z << 1) ^ ((z >>> 7) * 0x11d);
      z ^= ((y >>> i) & 1) * x;
    }
    return z;
  };
  const rsDivisor = (degree) => {
    const result = new Array(degree).fill(0);
    result[degree - 1] = 1;
    let root = 1;
    for (let i = 0; i < degree; i++) {
      for (let j = 0; j < degree; j++) {
        result[j] = gfMul(result[j], root);
        if (j + 1 < degree) result[j] ^= result[j + 1];
      }
      root = gfMul(root, 0x02);
    }
    return result;
  };
  const rsRemainder = (data, divisor) => {
    const result = new Array(divisor.length).fill(0);
    for (const b of data) {
      const factor = b ^ result.shift();
      result.push(0);
      for (let i = 0; i < divisor.length; i++) result[i] ^= gfMul(divisor[i], factor);
    }
    return result;
  };

  // --- Codewords -----------------------------------------------------------------
  const utf8 = (text) => Array.from(new TextEncoder().encode(String(text)));

  const chooseVersion = (byteLen) => {
    for (let ver = 1; ver <= 40; ver++) if (byteLen <= byteCapacity(ver)) return ver;
    throw new Error(`QR code: text is too long (${byteLen} bytes; at most ${MAX_BYTES} fit)`);
  };

  const dataBits = (bytes, ver) => {
    const bits = [];
    const put = (value, len) => { for (let i = len - 1; i >= 0; i--) bits.push((value >>> i) & 1); };
    put(0b0100, 4);                              // byte mode
    put(bytes.length, ver <= 9 ? 8 : 16);
    for (const b of bytes) put(b, 8);
    const capacity = dataCodewords(ver) * 8;
    put(0, Math.min(4, capacity - bits.length)); // terminator
    put(0, (8 - (bits.length % 8)) % 8);
    const out = [];
    for (let i = 0; i < bits.length; i += 8) {
      let v = 0;
      for (let j = 0; j < 8; j++) v = (v << 1) | bits[i + j];
      out.push(v);
    }
    for (let pad = 0xec; out.length < dataCodewords(ver); pad ^= 0xec ^ 0x11) out.push(pad);
    return out;
  };

  const withEcc = (data, ver) => {
    const numBlocks = NUM_BLOCKS[ver];
    const eccLen = ECC_PER_BLOCK[ver];
    const raw = Math.floor(rawDataModules(ver) / 8);
    const numShort = numBlocks - (raw % numBlocks);
    const shortLen = Math.floor(raw / numBlocks);
    const divisor = rsDivisor(eccLen);
    const blocks = [];
    for (let i = 0, k = 0; i < numBlocks; i++) {
      const dat = data.slice(k, k + shortLen - eccLen + (i < numShort ? 0 : 1));
      k += dat.length;
      const ecc = rsRemainder(dat, divisor);
      if (i < numShort) dat.push(0); // placeholder, skipped when interleaving
      blocks.push(dat.concat(ecc));
    }
    const result = [];
    for (let i = 0; i < blocks[0].length; i++) {
      blocks.forEach((block, j) => {
        if (i !== shortLen - eccLen || j >= numShort) result.push(block[i]);
      });
    }
    return result;
  };

  // --- Matrix ---------------------------------------------------------------------
  const alignmentPositions = (ver) => {
    if (ver === 1) return [];
    const count = Math.floor(ver / 7) + 2;
    const step = ver === 32 ? 26 : Math.ceil((ver * 4 + 4) / (count * 2 - 2)) * 2;
    const result = [6];
    for (let pos = ver * 4 + 10; result.length < count; pos -= step) result.splice(1, 0, pos);
    return result;
  };

  const MASKS = [
    (r, c) => (r + c) % 2 === 0,
    (r) => r % 2 === 0,
    (r, c) => c % 3 === 0,
    (r, c) => (r + c) % 3 === 0,
    (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
    (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
    (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
    (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
  ];

  const build = (ver, codewords) => {
    const n = ver * 4 + 17;
    const grid = Array.from({ length: n }, () => new Array(n).fill(false));
    const fixed = Array.from({ length: n }, () => new Array(n).fill(false));
    const setFn = (r, c, dark) => { grid[r][c] = dark; fixed[r][c] = true; };

    // Timing patterns, then finders (which overwrite their stretch of timing).
    for (let i = 0; i < n; i++) { setFn(6, i, i % 2 === 0); setFn(i, 6, i % 2 === 0); }
    for (const [cr, cc] of [[3, 3], [3, n - 4], [n - 4, 3]]) {
      for (let dr = -4; dr <= 4; dr++) {
        for (let dc = -4; dc <= 4; dc++) {
          const r = cr + dr, c = cc + dc;
          if (r < 0 || r >= n || c < 0 || c >= n) continue;
          const d = Math.max(Math.abs(dr), Math.abs(dc));
          setFn(r, c, d !== 2 && d !== 4);
        }
      }
    }
    const align = alignmentPositions(ver);
    const last = align.length - 1;
    align.forEach((ar, i) => align.forEach((ac, j) => {
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) return;
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) setFn(ar + dr, ac + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1);
      }
    }));

    const drawFormat = (mask) => {
      const data = (FORMAT_ECC_M << 3) | mask;
      let rem = data;
      for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
      const bits = ((data << 10) | rem) ^ 0x5412;
      const bit = (i) => ((bits >>> i) & 1) === 1;
      for (let i = 0; i <= 5; i++) setFn(i, 8, bit(i));
      setFn(7, 8, bit(6));
      setFn(8, 8, bit(7));
      setFn(8, 7, bit(8));
      for (let i = 9; i < 15; i++) setFn(8, 14 - i, bit(i));
      for (let i = 0; i < 8; i++) setFn(8, n - 1 - i, bit(i));
      for (let i = 8; i < 15; i++) setFn(n - 15 + i, 8, bit(i));
      setFn(n - 8, 8, true); // the always-dark module
    };
    drawFormat(0); // reserve the area; redrawn once the mask is chosen

    if (ver >= 7) {
      let rem = ver;
      for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
      const bits = (ver << 12) | rem;
      for (let i = 0; i < 18; i++) {
        const dark = ((bits >>> i) & 1) === 1;
        const a = n - 11 + (i % 3), b = Math.floor(i / 3);
        setFn(b, a, dark);
        setFn(a, b, dark);
      }
    }

    // Data in the zigzag order, two columns at a time from the right.
    let i = 0;
    const total = codewords.length * 8;
    for (let right = n - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      const upward = ((right + 1) & 2) === 0;
      for (let v = 0; v < n; v++) {
        const r = upward ? n - 1 - v : v;
        for (let j = 0; j < 2; j++) {
          const c = right - j;
          if (fixed[r][c] || i >= total) continue;
          grid[r][c] = ((codewords[i >>> 3] >>> (7 - (i & 7))) & 1) === 1;
          i++;
        }
      }
    }

    const applyMask = (m) => {
      for (let r = 0; r < n; r++) {
        for (let c = 0; c < n; c++) if (!fixed[r][c] && MASKS[m](r, c)) grid[r][c] = !grid[r][c];
      }
    };
    let best = 0, bestScore = Infinity;
    for (let m = 0; m < 8; m++) {
      applyMask(m);
      drawFormat(m);
      const score = penalty(grid);
      if (score < bestScore) { best = m; bestScore = score; }
      applyMask(m); // undo (XOR)
    }
    applyMask(best);
    drawFormat(best);
    return grid;
  };

  const FINDER_A = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0];
  const FINDER_B = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1];

  const penalty = (grid) => {
    const n = grid.length;
    let score = 0;
    const lines = [];
    for (let a = 0; a < n; a++) {
      lines.push(grid[a].map(Number));
      lines.push(grid.map((row) => Number(row[a])));
    }
    for (const line of lines) {
      for (let s = 0; s < n;) { // N1: runs of five or more
        let e = s;
        while (e < n && line[e] === line[s]) e++;
        if (e - s >= 5) score += 3 + (e - s - 5);
        s = e;
      }
      for (let s = 0; s + 11 <= n; s++) { // N3: finder-like patterns
        if (FINDER_A.every((v, k) => line[s + k] === v) || FINDER_B.every((v, k) => line[s + k] === v)) score += 40;
      }
    }
    let dark = 0;
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (grid[r][c]) dark++;
        if (r + 1 < n && c + 1 < n) { // N2: 2x2 blocks
          const v = grid[r][c];
          if (grid[r][c + 1] === v && grid[r + 1][c] === v && grid[r + 1][c + 1] === v) score += 3;
        }
      }
    }
    const total = n * n;
    score += Math.max(0, Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1) * 10; // N4
    return score;
  };

  const matrix = (text) => {
    const bytes = utf8(text);
    const ver = chooseVersion(bytes.length);
    const grid = build(ver, withEcc(dataBits(bytes, ver), ver));
    return {
      size: grid.length,
      version: ver,
      get: (row, col) => row >= 0 && col >= 0 && row < grid.length && col < grid.length && grid[row][col],
    };
  };

  const svg = (text, { size = 220, margin = 4, label } = {}) => {
    const m = matrix(text);
    const full = m.size + 2 * margin;
    let d = "";
    for (let r = 0; r < m.size; r++) {
      for (let c = 0; c < m.size;) {
        if (!m.get(r, c)) { c++; continue; }
        let e = c;
        while (e < m.size && m.get(r, e)) e++;
        d += `M${c + margin} ${r + margin}h${e - c}v1h${c - e}z`;
        c = e;
      }
    }
    const el = (tag, attrs) => {
      const node = document.createElementNS(SVG_NS, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      return node;
    };
    const root = el("svg", {
      class: "pg-qr", viewBox: `0 0 ${full} ${full}`, width: size, height: size,
      role: "img", "aria-label": label || "QR code", "shape-rendering": "crispEdges",
    });
    root.append(
      el("rect", { class: "pg-qr-bg", x: 0, y: 0, width: full, height: full, fill: "#fff" }),
      el("path", { class: "pg-qr-fg", d, fill: "#000", "shape-rendering": "crispEdges" }),
    );
    return root;
  };

  App.qr = { svg, matrix, MAX_BYTES };
})();
