/* Kenkui Studio front-end: GSAP + ScrollTrigger + SplitText + Lenis */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finePointer = matchMedia("(pointer: fine)").matches;
  gsap.registerPlugin(ScrollTrigger, SplitText);

  const VOICE_NAMES = ["Alba", "Marius", "Javert", "Jean", "Fantine", "Cosette", "Eponine", "Azelma", "Anna", "Vera",
    "Charles", "Paul", "George", "Mary", "Jane", "Michael", "Eve", "Bill", "Peter", "Stuart", "Caro"];
  // book-spine palette: pink, mustard, rust, navy, lavender, sky, rose, sage
  const AVATAR_GRADS = [
    ["#ecb4c9", "#d77f9f"], ["#f1cf8a", "#d8a24a"], ["#e08a72", "#b5533c"], ["#9cb6e6", "#34558f"],
    ["#d6cbff", "#8b6cf0"], ["#cfe5f7", "#7fb0dc"], ["#f6d1dd", "#e39bb5"], ["#cfe3c4", "#8fb47c"],
  ];

  // ------------------------------------------------------------------ smooth scroll (Lenis <-> GSAP)
  let lenis = null;
  if (!reduceMotion && typeof Lenis !== "undefined") {
    lenis = new Lenis({ duration: 1.15, smoothWheel: true, easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)) });
    lenis.on("scroll", ScrollTrigger.update);
    gsap.ticker.add((time) => lenis.raf(time * 1000));
    gsap.ticker.lagSmoothing(0);
    lenis.stop(); // until the intro finishes
  }

  function scrollToTarget(target) {
    let el = target === "#top" ? 0 : typeof target === "string" ? document.querySelector(target) : target;
    if (el === null) return;
    // Steps that are still locked (no book yet) send the reader to the upload panel instead.
    if (el && el.classList.contains("hidden")) el = $("upload");
    if (lenis) lenis.scrollTo(el, { offset: el === 0 ? 0 : -90, duration: 1.4 });
    else if (el === 0) window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
    else el.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  }

  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-scroll-to]");
    if (!link) return;
    e.preventDefault();
    scrollToTarget(link.dataset.scrollTo);
  });

  // ------------------------------------------------------------------ helpers
  const fmtMin = (m) => (m >= 60 ? `${Math.floor(m / 60)}h ${Math.round(m % 60)}m` : `${Math.max(1, Math.round(m))} min`);
  const fmtEta = (s) => (s == null ? "-" : s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`
    : s >= 60 ? `${Math.round(s / 60)} min` : `${Math.max(1, Math.round(s))}s`);
  const hash = (str) => [...str].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

  function toast(message, type = "info", ms = 4200) {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("toasts").appendChild(el);
    gsap.fromTo(el, { x: 40, autoAlpha: 0 }, { x: 0, autoAlpha: 1, duration: 0.5, ease: "expo.out" });
    setTimeout(() => gsap.to(el, { x: 40, autoAlpha: 0, duration: 0.4, ease: "power2.in", onComplete: () => el.remove() }), ms);
  }

  // ------------------------------------------------------------------ cursor + magnetic + tilt
  const cursor = document.querySelector(".cursor");
  if (finePointer && !reduceMotion) {
    const dot = cursor.querySelector(".cursor-dot");
    const ring = cursor.querySelector(".cursor-ring");
    const dx = gsap.quickTo(dot, "x", { duration: 0.08 }), dy = gsap.quickTo(dot, "y", { duration: 0.08 });
    const rx = gsap.quickTo(ring, "x", { duration: 0.45, ease: "power3" }), ry = gsap.quickTo(ring, "y", { duration: 0.45, ease: "power3" });
    gsap.set([dot, ring], { xPercent: -50, yPercent: -50, x: -100, y: -100 });
    window.addEventListener("pointermove", (e) => { dx(e.clientX); dy(e.clientY); rx(e.clientX); ry(e.clientY); });
    document.addEventListener("pointerover", (e) => {
      cursor.classList.toggle("is-hover", !!e.target.closest("a, button, select, label, input, .dropzone, [role=button]"));
    });
    document.addEventListener("pointerleave", () => cursor.classList.add("is-hidden"));
    document.addEventListener("pointerenter", () => cursor.classList.remove("is-hidden"));
  } else {
    cursor.remove();
  }

  function bindMagnetic(root = document) {
    if (!finePointer || reduceMotion) return;
    root.querySelectorAll(".magnetic:not([data-mag])").forEach((el) => {
      el.dataset.mag = "1";
      const xTo = gsap.quickTo(el, "x", { duration: 0.5, ease: "power3" });
      const yTo = gsap.quickTo(el, "y", { duration: 0.5, ease: "power3" });
      el.addEventListener("pointermove", (e) => {
        const r = el.getBoundingClientRect();
        xTo((e.clientX - r.left - r.width / 2) * 0.28);
        yTo((e.clientY - r.top - r.height / 2) * 0.4);
      });
      el.addEventListener("pointerleave", () => gsap.to(el, { x: 0, y: 0, duration: 0.9, ease: "elastic.out(1, 0.35)" }));
    });
  }

  function bindTilt() {
    if (!finePointer || reduceMotion) return;
    document.querySelectorAll(".tilt").forEach((card) => {
      card.addEventListener("pointermove", (e) => {
        const r = card.getBoundingClientRect();
        const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
        card.style.setProperty("--mx", `${px * 100}%`);
        card.style.setProperty("--my", `${py * 100}%`);
        gsap.to(card, { rotationY: (px - 0.5) * 10, rotationX: (0.5 - py) * 8, transformPerspective: 900, duration: 0.6, ease: "power3" });
      });
      card.addEventListener("pointerleave", () => gsap.to(card, { rotationX: 0, rotationY: 0, duration: 0.9, ease: "elastic.out(1, 0.4)" }));
    });
  }

  // ------------------------------------------------------------------ hero canvas waveform
  function heroWave() {
    const canvas = $("heroWave");
    const ctx = canvas.getContext("2d");
    let w = 0, h = 0, t = 0, visible = true;
    const mouse = { x: 0.5, y: 0.5, tx: 0.5, ty: 0.5 };

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = canvas.clientWidth; h = canvas.clientHeight;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);
    window.addEventListener("pointermove", (e) => { mouse.tx = e.clientX / innerWidth; mouse.ty = e.clientY / innerHeight; });
    ScrollTrigger.create({ trigger: ".hero", start: "top bottom", end: "bottom top", onToggle: (s) => (visible = s.isActive) });

    const LINES = 6;
    function draw() {
      if (!visible) return;
      t += reduceMotion ? 0 : 0.011;
      mouse.x += (mouse.tx - mouse.x) * 0.04;
      mouse.y += (mouse.ty - mouse.y) * 0.04;
      ctx.clearRect(0, 0, w, h);
      for (let i = 0; i < LINES; i++) {
        const p = i / (LINES - 1);
        const amp = h * 0.075 * (0.45 + p) * (0.55 + mouse.y * 0.9);
        const grad = ctx.createLinearGradient(0, 0, w, 0);
        grad.addColorStop(0, "rgba(166,139,255,0)");
        grad.addColorStop(0.5, `rgba(${(140 + 60 * p) | 0},${(110 + 50 * p) | 0},255,${0.08 + 0.3 * (1 - p)})`);
        grad.addColorStop(1, "rgba(227,155,181,0)");
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1 + (1 - p) * 1.4;
        ctx.beginPath();
        for (let x = 0; x <= w; x += 5) {
          const nx = x / w;
          const env = Math.sin(Math.PI * nx);
          const focus = Math.exp(-Math.pow((nx - mouse.x) * 3.2, 2));
          const y = h * 0.66
            + Math.sin(nx * 7 + t * (1 + p * 0.8) + i * 0.9) * amp * env * (0.55 + focus)
            + Math.sin(nx * 19 - t * 2.2 + i * 2) * amp * 0.22 * env;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
    }
    gsap.ticker.add(draw);
  }

  // ------------------------------------------------------------------ voice shelf (list + floating book) and avatars
  const gradFor = (name) => AVATAR_GRADS[hash(name) % AVATAR_GRADS.length];

  function voiceAvatars() {
    const box = $("voiceAvatars");
    box.innerHTML = "";
    [["Alba", "narrator"], ["Marius", "deep"], ["Cosette", "bright"]].forEach(([name, kind]) => {
      const [c1, c2] = gradFor(name);
      const el = document.createElement("div");
      el.className = "va";
      el.innerHTML = `<span class="va-face"></span><b></b><small></small>`;
      const face = el.querySelector(".va-face");
      face.style.backgroundImage = `linear-gradient(135deg, ${c1}, ${c2})`;
      face.textContent = name[0];
      el.querySelector("b").textContent = name;
      el.querySelector("small").textContent = kind;
      box.appendChild(el);
    });
  }

  function voiceShelf() {
    const list = $("marqueeTrack");
    const shelf = list.closest(".voices-right");
    const book = $("floatBook");
    const shown = VOICE_NAMES.slice(0, 8);
    list.innerHTML = "";
    shown.forEach((name, i) => {
      const li = document.createElement("li");
      li.innerHTML = `<button type="button" data-scroll-to="#charactersCard"><span></span><small></small></button>`;
      li.querySelector("span").textContent = name;
      li.querySelector("small").textContent = String(i + 1).padStart(2, "0");
      if (i === 3) li.classList.add("is-active");
      li.addEventListener("pointerenter", () => {
        list.querySelector(".is-active")?.classList.remove("is-active");
        li.classList.add("is-active");
        const [c1, c2] = gradFor(name);
        book.style.setProperty("--c1", c1);
        book.style.setProperty("--c2", c2);
        $("floatName").textContent = name;
      });
      list.appendChild(li);
    });

    if (!finePointer || reduceMotion) return;
    const xTo = gsap.quickTo(book, "x", { duration: 0.6, ease: "power3" });
    const yTo = gsap.quickTo(book, "y", { duration: 0.6, ease: "power3" });
    const rTo = gsap.quickTo(book, "rotation", { duration: 0.8, ease: "power3" });
    let lastX = 0;
    shelf.addEventListener("pointermove", (e) => {
      const r = shelf.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      xTo(x + 40); yTo(y - 100);
      rTo(gsap.utils.clamp(-14, 14, (x - lastX) * 0.8) + 6);
      lastX = x;
    });
    list.addEventListener("pointerenter", () => gsap.to(book, { autoAlpha: 1, scale: 1, duration: 0.4, ease: "back.out(2)" }));
    list.addEventListener("pointerleave", () => gsap.to(book, { autoAlpha: 0, scale: 0.85, duration: 0.3 }));
  }

  // ------------------------------------------------------------------ intro + scroll reveals
  function heroIn() {
    const split = SplitText.create("#heroTitle", { type: "words,chars", mask: "words", charsClass: "char" });
    gsap.from(split.chars, { yPercent: 115, duration: 1.2, ease: "expo.out", stagger: 0.02, delay: 0.3 });
    gsap.from(".mega-letter", { yPercent: 40, autoAlpha: 0, duration: 1.1, ease: "expo.out", stagger: 0.07 });
    gsap.from(".umlaut b", { scale: 0, duration: 0.9, ease: "elastic.out(1, 0.4)", stagger: 0.12, delay: 0.5 });
    gsap.from(".spine", { yPercent: -160, autoAlpha: 0, duration: 1.1, ease: "bounce.out", stagger: 0.09, delay: 0.25, clearProps: "transform,opacity,visibility" });
    gsap.from(".hero-rule-fill", { scaleX: 0, transformOrigin: "left", duration: 1.6, ease: "expo.inOut", delay: 0.6 });
    gsap.from(".hero .reveal-up", { y: 34, autoAlpha: 0, duration: 1.1, ease: "expo.out", stagger: 0.1, delay: 0.35 });
    gsap.from(".nav", { y: -30, autoAlpha: 0, duration: 1, ease: "expo.out", delay: 0.15 });
    document.querySelectorAll("[data-count]").forEach((el) => {
      const o = { v: 0 };
      gsap.to(o, { v: +el.dataset.count, duration: 1.8, delay: 0.6, ease: "power3.out", onUpdate: () => (el.textContent = Math.round(o.v)) });
    });
  }

  function intro() {
    const done = () => {
      document.body.classList.remove("is-loading");
      $("intro")?.remove();
      lenis?.start();
      ScrollTrigger.refresh();
    };
    if (reduceMotion) {
      done();
      document.querySelectorAll("[data-count]").forEach((el) => (el.textContent = el.dataset.count));
      return;
    }
    gsap.timeline({ onComplete: done })
      .to(".intro-bars span", { scaleY: 1, duration: 0.45, ease: "sine.inOut", stagger: { each: 0.06, yoyo: true, repeat: 1 } })
      .from(".intro-word", { yPercent: 60, autoAlpha: 0, duration: 0.8, ease: "expo.out" }, 0.1)
      .to("#intro", { clipPath: "inset(0% 0% 100% 0%)", duration: 0.9, ease: "expo.inOut" }, "+=0.1")
      .add(heroIn, "-=0.5");
  }

  function scrollReveals() {
    if (reduceMotion) return;
    document.querySelectorAll(".split-reveal").forEach((el) => {
      const split = SplitText.create(el, { type: "lines", mask: "lines" });
      gsap.from(split.lines, {
        yPercent: 105, duration: 1.1, ease: "expo.out", stagger: 0.1,
        scrollTrigger: { trigger: el, start: "top 82%" },
      });
    });
    gsap.from(".how-card", {
      y: 70, autoAlpha: 0, duration: 1.1, ease: "expo.out", stagger: 0.12,
      scrollTrigger: { trigger: ".how-grid", start: "top 85%" },
    });
    gsap.from("#upload", { y: 60, autoAlpha: 0, duration: 1.1, ease: "expo.out", scrollTrigger: { trigger: "#upload", start: "top 88%" } });
    gsap.to(".glow-a", { yPercent: 40, ease: "none", scrollTrigger: { start: 0, end: "max", scrub: 1 } });
    gsap.to(".hero-inner", { yPercent: -12, autoAlpha: 0.2, ease: "none", scrollTrigger: { trigger: ".hero", start: "top top", end: "bottom top", scrub: true } });
  }

  // Step nav highlights the panel in view
  function stepNav() {
    document.querySelectorAll(".steps a").forEach((link) => {
      ScrollTrigger.create({
        trigger: `#${link.dataset.step}`, start: "top 55%", end: "bottom 45%",
        onToggle: (s) => link.classList.toggle("is-active", s.isActive),
      });
    });
  }

  function revealPanel(id) {
    const el = $(id);
    const wasHidden = el.classList.contains("hidden");
    el.classList.remove("hidden");
    document.querySelector(`.steps a[data-step="${id}"]`)?.classList.remove("is-locked");
    if (wasHidden && !reduceMotion) gsap.fromTo(el, { y: 60, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 1, ease: "expo.out" });
  }

  // ------------------------------------------------------------------ engine status
  let lastEngineState = null;
  async function refreshEngine() {
    try {
      const s = await (await fetch("/api/status")).json();
      const pill = $("engineStatus");
      pill.dataset.state = s.tts;
      pill.querySelector(".engine-label").textContent =
        s.tts === "ready" ? "Voices ready" : s.tts === "error" ? "Engine error" : "Warming up voices";
      pill.title = s.tts === "error" ? s.error : `Local voice engine (${s.device})`;
      if (lastEngineState && lastEngineState !== "ready" && s.tts === "ready") toast("Voice engine is ready.", "success");
      if (s.tts === "error" && lastEngineState !== "error") toast(`Voice engine failed: ${s.error}`, "error", 9000);
      lastEngineState = s.tts;
      if (s.tts === "loading" || s.tts === "idle") setTimeout(refreshEngine, 2500);
    } catch {
      setTimeout(refreshEngine, 5000);
    }
  }

  // ------------------------------------------------------------------ upload
  let currentBookId = null;
  let voices = [];

  const fileInput = $("fileInput"), uploadArea = $("uploadArea"), uploadStatus = $("uploadStatus");

  $("chooseBtn").addEventListener("click", (e) => { e.stopPropagation(); fileInput.click(); });
  uploadArea.addEventListener("click", () => fileInput.click());
  uploadArea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); }
  });
  ["dragenter", "dragover"].forEach((ev) => uploadArea.addEventListener(ev, (e) => { e.preventDefault(); uploadArea.classList.add("drag"); }));
  ["dragleave", "dragend"].forEach((ev) => uploadArea.addEventListener(ev, () => uploadArea.classList.remove("drag")));
  uploadArea.addEventListener("drop", (e) => {
    e.preventDefault();
    uploadArea.classList.remove("drag");
    if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", () => { if (fileInput.files[0]) uploadFile(fileInput.files[0]); fileInput.value = ""; });

  async function uploadFile(file) {
    if (!/\.(epub|pdf)$/i.test(file.name)) { toast("Please choose an .epub or .pdf file.", "error"); return; }
    uploadArea.classList.add("is-busy");
    uploadStatus.textContent = `Analyzing "${file.name}"...`;
    resetRender();
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await fetch("/api/upload", { method: "POST", body: form });
      const data = await res.json().catch(() => ({ error: `Server error (${res.status})` }));
      if (!res.ok) { uploadStatus.textContent = data.error || "Upload failed."; toast(data.error || "Upload failed.", "error"); return; }

      currentBookId = data.book_id;
      voices = data.voices || [];
      const nChars = data.roles.length - 2;
      uploadStatus.textContent = `Loaded "${data.filename}".`;
      renderSummary(data, nChars);

      $("noticeBanner").textContent = data.notice || "";
      $("noticeBanner").style.display = data.notice ? "block" : "none";
      $("titleInput").value = data.title || "";
      $("authorInput").value = data.author || "";
      renderChapters(data.chapters);
      renderCast(data.roles, data.cast);

      ["bookCard", "charactersCard", "generateCard"].forEach(revealPanel);
      document.querySelector('.steps a[data-step="upload"]').classList.add("is-done");
      ScrollTrigger.refresh();
      toast(`Found ${data.chapters.length} chapters and ${nChars} speaking character${nChars === 1 ? "" : "s"}.`, "success");
      setTimeout(() => scrollToTarget("#bookCard"), 500);
    } catch (err) {
      uploadStatus.textContent = `Upload failed: ${err.message}`;
      toast(`Upload failed: ${err.message}`, "error");
    } finally {
      uploadArea.classList.remove("is-busy");
    }
  }

  function renderSummary(data, nChars) {
    const box = $("coverBox");
    box.querySelector("img")?.remove();
    $("coverFallback").textContent = data.title;
    if (data.has_cover) {
      const img = new Image();
      img.alt = "";
      img.onload = () => box.appendChild(img);
      img.src = `/api/books/${data.book_id}/cover`;
    }
    $("summaryTitle").textContent = data.title;
    $("summaryAuthor").textContent = data.author ? `by ${data.author}` : "Unknown author";
    $("summaryChips").innerHTML = "";
    [[data.chapters.length, "chapters"], [fmtMin(data.total_minutes), "of audio"], [nChars, nChars === 1 ? "character" : "characters"]]
      .forEach(([b, t]) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.innerHTML = `<b></b> ${t}`;
        chip.querySelector("b").textContent = b;
        $("summaryChips").appendChild(chip);
      });
    const summary = $("bookSummary");
    summary.classList.remove("hidden");
    if (!reduceMotion) {
      gsap.fromTo(summary, { y: 30, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.9, ease: "expo.out" });
      gsap.fromTo(box, { rotationY: -35, transformPerspective: 600 }, { rotationY: 0, duration: 1.4, ease: "expo.out" });
    }
  }

  // ------------------------------------------------------------------ chapters
  const chapterBoxes = () => [...$("chapterList").querySelectorAll("input[type=checkbox]")];

  function renderChapters(chapters) {
    const list = $("chapterList");
    list.innerHTML = "";
    chapters.forEach((ch, i) => {
      const row = document.createElement("label");
      row.className = "chapter-row";
      row.innerHTML = `<input type="checkbox" checked><span class="toggle"></span><span class="chapter-idx"></span><span class="chapter-title"></span><span class="chapter-meta"></span>`;
      const cb = row.querySelector("input");
      cb.value = ch.index;
      cb.dataset.minutes = ch.minutes;
      cb.addEventListener("change", updateChapterSummary);
      row.querySelector(".chapter-idx").textContent = String(i + 1).padStart(2, "0");
      row.querySelector(".chapter-title").textContent = ch.title;
      row.querySelector(".chapter-meta").textContent = `${ch.words.toLocaleString()} words · ${fmtMin(ch.minutes)}`;
      list.appendChild(row);
    });
    if (!reduceMotion) gsap.from(list.children, { x: -20, autoAlpha: 0, duration: 0.6, ease: "expo.out", stagger: 0.025, delay: 0.3 });
    updateChapterSummary();
  }

  function updateChapterSummary() {
    const all = chapterBoxes();
    const sel = all.filter((c) => c.checked);
    const mins = sel.reduce((a, c) => a + parseFloat(c.dataset.minutes), 0);
    $("chapterSummary").textContent = `${sel.length} of ${all.length} chapters · about ${fmtMin(mins)} of audio`;
    $("metaChapters").textContent = sel.length;
    $("metaLength").textContent = sel.length ? fmtMin(mins) : "-";
  }

  const setChecks = (fn) => { chapterBoxes().forEach((c, i) => (c.checked = fn(i))); updateChapterSummary(); };
  $("selectAll").addEventListener("click", () => setChecks(() => true));
  $("selectFirst").addEventListener("click", () => setChecks((i) => i === 0));
  $("selectNone").addEventListener("click", () => setChecks(() => false));

  // ------------------------------------------------------------------ cast
  const PLAY_ICON = `<svg viewBox="0 0 24 24"><path d="M8 5l11 7-11 7z" fill="currentColor" stroke="none"/></svg>`;
  const LOAD_ICON = `<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9" /></svg>`;

  function renderCast(roles, cast) {
    const grid = $("characterList");
    grid.innerHTML = "";
    roles.forEach((role) => {
      const card = document.createElement("article");
      card.className = "cast-card";
      const [c1, c2] = AVATAR_GRADS[hash(role.name) % AVATAR_GRADS.length];
      const sub = role.name === "Narrator" ? "reads the prose"
        : role.name === "Other dialogue" ? "untagged speech"
        : `${role.lines} lines${role.gender !== "unknown" ? " · " + role.gender : ""}`;
      const quote = role.sample
        || (role.name === "Narrator" ? "Carries the story between the lines." : "Voices anyone the book doesn't name.");

      card.innerHTML = `
        <div class="cast-top">
          <div class="avatar"></div>
          <div style="min-width:0"><div class="cast-name"></div><div class="cast-sub"></div></div>
          <div class="eq cast-eq"><i></i><i></i><i></i><i></i></div>
        </div>
        <p class="cast-quote"></p>
        <div class="cast-controls">
          <div class="select"><select aria-label="Voice"></select></div>
          <button type="button" class="btn btn-icon" aria-label="Preview voice">${PLAY_ICON}</button>
        </div>`;
      const avatar = card.querySelector(".avatar");
      avatar.style.background = `linear-gradient(135deg, ${c1}, ${c2})`;
      avatar.textContent = role.name.replace(/^(Mr|Mrs|Ms|Miss|Dr|Sir|Lady|Lord)\.?\s+/, "").charAt(0);
      card.querySelector(".cast-name").textContent = role.name;
      card.querySelector(".cast-sub").textContent = sub;
      card.querySelector(".cast-quote").textContent = role.sample ? `“${quote}”` : quote;

      const select = card.querySelector("select");
      select.dataset.character = role.name;
      voices.forEach((v) => {
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = `${v.name} · ${v.gender}`;
        if (v.id === cast[role.name]) opt.selected = true;
        select.appendChild(opt);
      });
      const btn = card.querySelector(".btn-icon");
      btn.addEventListener("click", () => previewVoice(role, select, btn, card));
      select.addEventListener("change", () => {
        if (!reduceMotion) gsap.fromTo(avatar, { scale: 0.8 }, { scale: 1, duration: 0.6, ease: "elastic.out(1, 0.4)" });
      });
      grid.appendChild(card);
    });
    if (!reduceMotion) {
      gsap.from(grid.children, {
        y: 40, autoAlpha: 0, duration: 0.9, ease: "expo.out", stagger: 0.05,
        scrollTrigger: { trigger: grid, start: "top 85%" },
      });
    }
  }

  // ------------------------------------------------------------------ preview player + visualiser
  const audio = $("previewAudio");
  const player = $("player");
  const viz = $("playerViz");
  const vctx = viz.getContext("2d");
  let audioCtx = null, analyser = null, freq = null;
  let playingCard = null, playerShown = false;
  gsap.set(player, { y: 0, yPercent: 180 });

  function ensureAnalyser() {
    if (audioCtx) return;
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const src = audioCtx.createMediaElementSource(audio);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 128;
      analyser.smoothingTimeConstant = 0.75;
      src.connect(analyser);
      analyser.connect(audioCtx.destination);
      freq = new Uint8Array(analyser.frequencyBinCount);
    } catch { audioCtx = null; }
  }

  const vizGrad = vctx.createLinearGradient(0, 0, viz.width, 0);
  vizGrad.addColorStop(0, "#c4b5fd");
  vizGrad.addColorStop(1, "#7c5cf0");
  function drawViz() {
    const W = viz.width, H = viz.height, bars = 36, gap = 3;
    const bw = (W - gap * (bars - 1)) / bars;
    vctx.clearRect(0, 0, W, H);
    if (analyser && !audio.paused) analyser.getByteFrequencyData(freq);
    vctx.fillStyle = vizGrad;
    for (let i = 0; i < bars; i++) {
      const v = analyser && !audio.paused ? freq[Math.min(freq.length - 1, Math.floor(i * 0.9) + 1)] / 255 : 0;
      const bh = Math.max(3, v * H * 0.95);
      const x = i * (bw + gap);
      vctx.beginPath();
      vctx.roundRect ? vctx.roundRect(x, (H - bh) / 2, bw, bh, bw / 2) : vctx.rect(x, (H - bh) / 2, bw, bh);
      vctx.fill();
    }
    $("playerProgress").style.width = audio.duration ? `${(audio.currentTime / audio.duration) * 100}%` : "0%";
  }
  gsap.ticker.add(() => { if (playerShown) drawViz(); });

  function showPlayer(show) {
    if (show === playerShown) return;
    playerShown = show;
    gsap.to(player, { yPercent: show ? 0 : 180, duration: show ? 0.8 : 0.5, ease: show ? "expo.out" : "power3.in" });
  }

  function setPlaying(card) {
    playingCard?.classList.remove("is-playing");
    playingCard = card;
    card?.classList.add("is-playing");
    player.classList.toggle("is-playing", !!card && !audio.paused);
  }

  audio.addEventListener("play", () => { player.classList.add("is-playing"); playingCard?.classList.add("is-playing"); });
  audio.addEventListener("pause", () => { player.classList.remove("is-playing"); playingCard?.classList.remove("is-playing"); });
  audio.addEventListener("ended", () => { player.classList.remove("is-playing"); playingCard?.classList.remove("is-playing"); });

  $("playerToggle").addEventListener("click", () => {
    if (!audio.src) return;
    audioCtx?.resume();
    audio.paused ? audio.play().catch(() => {}) : audio.pause();
  });
  $("playerClose").addEventListener("click", () => { audio.pause(); showPlayer(false); setPlaying(null); });

  async function previewVoice(role, select, btn, card) {
    const voiceId = select.value;
    const voiceName = select.options[select.selectedIndex].textContent;
    ensureAnalyser();
    audioCtx?.resume();
    btn.disabled = true;
    btn.classList.add("is-loading");
    btn.innerHTML = LOAD_ICON;
    $("previewStatus").textContent = `Synthesizing ${role.name} as ${voiceName}...`;
    try {
      const res = await fetch("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ voice: voiceId, text: role.sample || "" }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || res.statusText);
      }
      const blob = await res.blob();
      if (audio.src) URL.revokeObjectURL(audio.src);
      audio.src = URL.createObjectURL(blob);
      $("playerRole").textContent = role.name;
      $("playerVoice").textContent = voiceName;
      setPlaying(card);
      showPlayer(true);
      await audio.play().catch(() => {});
      $("previewStatus").textContent = "";
    } catch (err) {
      $("previewStatus").textContent = "";
      toast(`Preview failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.classList.remove("is-loading");
      btn.innerHTML = PLAY_ICON;
    }
  }

  // ------------------------------------------------------------------ render job
  const generateBtn = $("generateBtn"), cancelBtn = $("cancelBtn"), generateStatus = $("generateStatus");
  const downloadLink = $("downloadLink");
  const RING_LEN = 2 * Math.PI * 88;
  const ringState = { p: 0 };
  let currentJob = null, pollTimer = null, eqTween = null, lastStatus = null;

  const liveEq = $("liveEq");
  liveEq.innerHTML = "<i></i>".repeat(56);
  const eqBars = liveEq.querySelectorAll("i");

  function setRing(p) {
    gsap.to(ringState, {
      p, duration: 0.9, ease: "power3.out",
      onUpdate: () => {
        $("ringFill").style.strokeDashoffset = RING_LEN * (1 - ringState.p);
        $("ringPct").textContent = Math.round(ringState.p * 100);
      },
    });
    $("progressBar").style.width = `${Math.round(p * 100)}%`;
  }

  function setLive(on) {
    liveEq.classList.toggle("is-live", on);
    eqTween?.kill();
    eqTween = null;
    if (on && !reduceMotion) {
      eqTween = gsap.to(eqBars, {
        scaleY: () => gsap.utils.random(0.12, 1), duration: 0.28, ease: "sine.inOut",
        stagger: { each: 0.012, from: "center" }, repeat: -1, yoyo: true, repeatRefresh: true,
      });
    } else {
      gsap.to(eqBars, { scaleY: 0.08, duration: 0.6, ease: "power3.out" });
    }
  }

  function setRunning(running) {
    generateBtn.disabled = running;
    cancelBtn.classList.toggle("hidden", !running);
    $("progressWrap").classList.toggle("hidden", !running);
    setLive(running);
  }

  function resetRender() {
    clearTimeout(pollTimer);
    currentJob = null;
    downloadLink.classList.add("hidden");
    setRunning(false);
    setRing(0);
    $("ringLabel").textContent = "Idle";
    $("metaEta").textContent = "-";
    generateStatus.textContent = "Ready when you are.";
  }

  function burst() {
    if (reduceMotion) return;
    const wrap = $("burst");
    const colors = ["#ecb4c9", "#d8a24a", "#b5533c", "#9cc3e6", "#a68bff", "#f3f2f7"];
    for (let i = 0; i < 36; i++) {
      const p = document.createElement("i");
      p.style.background = colors[i % colors.length];
      wrap.appendChild(p);
      const angle = (i / 36) * Math.PI * 2 + gsap.utils.random(-0.2, 0.2);
      const dist = gsap.utils.random(120, 220);
      gsap.fromTo(p, { x: 0, y: 0, scale: 1, rotation: 0, autoAlpha: 1 }, {
        x: Math.cos(angle) * dist, y: Math.sin(angle) * dist, rotation: gsap.utils.random(-360, 360),
        scale: 0.2, autoAlpha: 0, duration: gsap.utils.random(1, 1.6), ease: "expo.out", onComplete: () => p.remove(),
      });
    }
    gsap.fromTo(".ring-wrap", { scale: 0.94 }, { scale: 1, duration: 1.2, ease: "elastic.out(1, 0.35)" });
  }

  generateBtn.addEventListener("click", async () => {
    if (!currentBookId) return;
    const chapters = chapterBoxes().filter((c) => c.checked).map((c) => parseInt(c.value, 10));
    if (!chapters.length) { toast("Select at least one chapter.", "error"); scrollToTarget("#bookCard"); return; }
    const voiceMap = {};
    $("characterList").querySelectorAll("select").forEach((s) => (voiceMap[s.dataset.character] = s.value));

    downloadLink.classList.add("hidden");
    setRing(0);
    try {
      const res = await fetch("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          book_id: currentBookId, voice_map: voiceMap, chapters,
          title: $("titleInput").value, author: $("authorInput").value,
        }),
      });
      const data = await res.json();
      if (!res.ok) { toast(data.error || "Generation failed.", "error"); return; }
      currentJob = data.job_id;
      lastStatus = null;
      setRunning(true);
      poll();
    } catch (err) {
      toast(`Generation error: ${err.message}`, "error");
    }
  });

  cancelBtn.addEventListener("click", async () => {
    if (!currentJob) return;
    cancelBtn.disabled = true;
    generateStatus.textContent = "Stopping after the current passage...";
    await fetch(`/api/jobs/${currentJob}/cancel`, { method: "POST" }).catch(() => {});
    cancelBtn.disabled = false;
  });

  const LABELS = { queued: "Queued", loading: "Loading", synthesizing: "Narrating", encoding: "Encoding", done: "Complete", error: "Failed", cancelled: "Stopped" };

  async function poll() {
    clearTimeout(pollTimer);
    const jobId = currentJob;
    if (!jobId) return;
    try {
      const job = await (await fetch(`/api/jobs/${jobId}`)).json();
      if (jobId !== currentJob) return;
      setRing(job.progress || 0);
      $("ringLabel").textContent = LABELS[job.status] || job.status;
      $("metaEta").textContent = job.status === "synthesizing" ? fmtEta(job.eta_seconds) : job.status === "done" ? "0s" : "-";
      generateStatus.textContent = job.message || job.status;

      if (job.status !== lastStatus) {
        lastStatus = job.status;
        if (job.status === "done") {
          setRunning(false);
          downloadLink.href = job.download_url;
          downloadLink.setAttribute("download", job.filename);
          $("downloadLabel").textContent = `Download ${job.filename}`;
          downloadLink.classList.remove("hidden");
          if (!reduceMotion) gsap.fromTo(downloadLink, { y: 20, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.8, ease: "expo.out" });
          document.querySelectorAll(".steps a").forEach((a) => a.classList.add("is-done"));
          burst();
          toast("Your audiobook is ready.", "success", 6000);
          return;
        }
        if (job.status === "error") { setRunning(false); toast(job.message || "Generation failed.", "error", 9000); return; }
        if (job.status === "cancelled") { setRunning(false); toast("Render stopped. Finished chapters are cached."); return; }
      }
    } catch { /* transient: keep polling */ }
    pollTimer = setTimeout(poll, 1500);
  }

  // ------------------------------------------------------------------ boot
  voiceAvatars();
  voiceShelf();
  heroWave();
  scrollReveals();
  stepNav();
  bindMagnetic();
  bindTilt();
  refreshEngine();
  setLive(false);
  intro();
})();
