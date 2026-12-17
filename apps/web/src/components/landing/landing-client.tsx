"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

const leadPool = [
  ["Karthik V.", "AC Repair · Madurai"],
  ["Deepa R.", "Plumbing · Trichy"],
  ["Suresh M.", "Electrical · Salem"],
  ["Meena K.", "AC Repair · Coimbatore"],
  ["Arun P.", "Appliance · Chennai"],
  ["Lakshmi S.", "Plumbing · Bengaluru"],
];

export function LandingClient() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [leadsVal, setLeadsVal] = useState(24);
  const [callsVal, setCallsVal] = useState(8);
  const [pulseLeads, setPulseLeads] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [leadList, setLeadList] = useState([
    { name: "Rajesh Kumar", svc: "AC Repair · Coimbatore", score: "92", scoreClass: "lp-score-hot", status: "New", statusClass: "lp-st-new" },
    { name: "Priya Sharma", svc: "Plumbing · Chennai", score: "76", scoreClass: "lp-score-warm", status: "Qualified", statusClass: "lp-st-qual" },
    { name: "Arjun Nair", svc: "Electrical · Bengaluru", score: "88", scoreClass: "lp-score-hot", status: "New", statusClass: "lp-st-new" },
  ]);

  // Navbar scroll
  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 40);
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Live counters
  useEffect(() => {
    const counterTimer = setInterval(() => {
      if (Math.random() > 0.7) {
        setLeadsVal((v) => v + 1);
        setPulseLeads(true);
        setTimeout(() => setPulseLeads(false), 350);
      }
      if (Math.random() > 0.82) {
        setCallsVal((v) => v + 1);
      }
    }, 4500);

    let idx = 0;
    const leadsTimer = setInterval(() => {
      const data = leadPool[idx % leadPool.length];
      idx++;
      setLeadList((prev) => [
        {
          name: data[0],
          svc: data[1],
          score: String(Math.floor(Math.random() * 15) + 82),
          scoreClass: "lp-score-hot",
          status: "New",
          statusClass: "lp-st-new",
        },
        ...prev.slice(0, 2),
      ]);
    }, 5500);

    return () => {
      clearInterval(counterTimer);
      clearInterval(leadsTimer);
    };
  }, []);

  // Intersection observer for reveal animations
  useEffect(() => {
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add("visible");
          }
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -40px 0px" }
    );

    document.querySelectorAll(".lp-reveal").forEach((el, i) => {
      (el as HTMLElement).style.transitionDelay = `${(i % 4) * 0.08}s`;
      io.observe(el);
    });

    return () => io.disconnect();
  }, []);

  return (
    <>
      {/* ════════════════ NAV ════════════════ */}
      <nav className={`lp-nav${scrolled ? " scrolled" : ""}`} id="lp-nav" aria-label="Main navigation">
        <div className="lp-nav-row">
          <Link href="/" className="lp-nav-logo">
            <div className="lp-nav-mark" aria-hidden="true">📞</div>
            <span className="lp-nav-name">MissedCall<span> AI</span></span>
          </Link>
          <div className="lp-nav-links" role="list">
            <Link href="/services">Find Services</Link>
            <Link href="#how-it-works">How It Works</Link>
            <Link href="#features">Features</Link>
            <Link href="/pricing">Pricing</Link>
          </div>
          <div className="lp-nav-actions">
            <Link href="/login" className="lp-nav-login lp-keep">Login</Link>
            <Link href="/signup" className="lp-nav-cta">Get Started →</Link>
            <button
              className="lp-burger"
              id="lp-burger"
              aria-label="Open menu"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(!mobileOpen)}
            >
              <span style={mobileOpen ? { transform: "rotate(45deg) translate(5px,5px)" } : undefined} />
              <span style={mobileOpen ? { opacity: 0 } : undefined} />
              <span style={mobileOpen ? { transform: "rotate(-45deg) translate(5px,-5px)" } : undefined} />
            </button>
          </div>
        </div>
        <div className={`lp-nav-mobile${mobileOpen ? " open" : ""}`} id="lp-mobile-nav" role="navigation" aria-label="Mobile navigation">
          <Link href="/services" onClick={() => setMobileOpen(false)}>Find Services</Link>
          <Link href="#how-it-works" onClick={() => setMobileOpen(false)}>How It Works</Link>
          <Link href="#features" onClick={() => setMobileOpen(false)}>Features</Link>
          <Link href="/pricing" onClick={() => setMobileOpen(false)}>Pricing</Link>
          <Link href="/login" onClick={() => setMobileOpen(false)}>Business Login</Link>
          <Link href="/signup" onClick={() => setMobileOpen(false)}>Start Free Trial →</Link>
        </div>
      </nav>

      {/* ════════════════ HERO ════════════════ */}
      <section className="lp-hero" aria-labelledby="hero-headline">
        <div className="lp-aurora lp-aurora-1" aria-hidden="true" />
        <div className="lp-aurora lp-aurora-2" aria-hidden="true" />
        <div className="lp-aurora lp-aurora-3" aria-hidden="true" />
        <div className="lp-hero-grid" aria-hidden="true" />

        <div className="lp-orb lp-orb-1" aria-hidden="true">📞</div>
        <div className="lp-orb lp-orb-2" aria-hidden="true">💬</div>
        <div className="lp-orb lp-orb-3" aria-hidden="true">✅</div>
        <div className="lp-orb lp-orb-4" aria-hidden="true">📊</div>

        <div className="lp-hero-content">
          <div className="lp-chip">
            <div className="lp-chip-dot" aria-hidden="true">✦</div>
            AI-Powered · WhatsApp-First · Built for India
          </div>

          <h1 className="lp-h1" id="hero-headline">
            Never Lose a<br />
            <span className="lp-grad">Missed Call</span><br />
            Lead Again
          </h1>

          <p className="lp-sub">
            When customers call and you miss it, MissedCall AI replies on WhatsApp
            in 3 seconds, qualifies the lead automatically, and puts a hot prospect
            in your dashboard — while you&apos;re still busy.
          </p>

          <div className="lp-hero-btns">
            <Link href="/signup" className="lp-btn-main">
              <span>🚀</span> Start Free Trial
            </Link>
            <Link href="/services" className="lp-btn-ghost">
              <span>🔍</span> Find Nearby Services
            </Link>
          </div>

          <div className="lp-trust">
            <div className="lp-trust-item"><span className="lp-trust-ic">✓</span> 14-day free trial</div>
            <div className="lp-trust-item"><span className="lp-trust-ic">✓</span> No credit card needed</div>
            <div className="lp-trust-item"><span className="lp-trust-ic">✓</span> Setup in 5 minutes</div>
          </div>

          <p className="lp-customer-cta">
            Looking for a technician? <Link href="/services">Find verified providers near you on live map →</Link>
          </p>
        </div>

        {/* Hero Dashboard Visual with 3D floating badges */}
        <div className="lp-hero-visual" id="demo" aria-label="Live dashboard demo">
          {/* Floating 3D Badge 1 */}
          <div className="lp-3d-floating-badge badge-left">
            <span style={{ fontSize: "18px" }}>⚡</span>
            <div>
              <div style={{ color: "var(--teal)", fontSize: "11px", textTransform: "uppercase" }}>Auto-Responder</div>
              <div>WhatsApp sent in 2.8s</div>
            </div>
          </div>

          {/* Floating 3D Badge 2 */}
          <div className="lp-3d-floating-badge badge-right">
            <span style={{ fontSize: "18px" }}>🎯</span>
            <div>
              <div style={{ color: "var(--green)", fontSize: "11px", textTransform: "uppercase" }}>Lead Qualified</div>
              <div>AC Compressor Issue · High Score</div>
            </div>
          </div>

          <div className="lp-hero-dash">
            <div className="lp-hero-dash-bar">
              <div className="lp-hdots"><span /><span /><span /></div>
              <div className="lp-hurl">
                <span className="lp-hurl-dot" />
                <span>app.missedcall.ai/dashboard</span>
              </div>
              <div className="lp-hlive">
                <span className="lp-hlive-dot" />LIVE
              </div>
            </div>
            <div className="lp-hero-dash-body">
              <div className="lp-hero-dash-greeting">Good morning, Raj 👋</div>
              <div className="lp-dash-tiles">
                <div className="lp-dash-tile" style={pulseLeads ? { transform: "scale(1.05)", transition: "transform 0.35s" } : { transition: "transform 0.35s" }}>
                  <div className="lp-dash-tile-val lp-grad" id="db-leads">{leadsVal}</div>
                  <div className="lp-dash-tile-lbl">New Leads Today</div>
                  <div className="lp-dash-tile-badge lp-badge-up">↑ 18% vs yesterday</div>
                </div>
                <div className="lp-dash-tile">
                  <div className="lp-dash-tile-val" id="db-calls" style={{ color: "var(--green)" }}>{callsVal}</div>
                  <div className="lp-dash-tile-lbl">Calls Recovered</div>
                  <div className="lp-dash-tile-badge lp-badge-up">100% response rate</div>
                </div>
                <div className="lp-dash-tile">
                  <div className="lp-dash-tile-val" style={{ color: "var(--amber)" }}>₹12K</div>
                  <div className="lp-dash-tile-lbl">Revenue Pipeline</div>
                  <div className="lp-dash-tile-badge lp-badge-live">● Live</div>
                </div>
              </div>
              <div className="lp-dash-table">
                <div className="lp-dash-th"><span>Lead</span><span>Score</span><span>Status</span></div>
                {leadList.map((item, i) => (
                  <div key={i} className="lp-dash-tr row-new">
                    <div>
                      <div className="lp-dash-name">{item.name}</div>
                      <div className="lp-dash-svc">{item.svc}</div>
                    </div>
                    <div><span className={item.scoreClass}>{item.score}</span></div>
                    <div><span className={item.statusClass}>{item.status}</span></div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ════════════════ INFINITE TICKER ════════════════ */}
      <section className="lp-ticker" aria-label="Key metrics">
        <div className="lp-ticker-track" id="lp-ticker-track">
          {[...Array(2)].map((_, setIdx) => (
            <div key={setIdx} style={{ display: "contents" }}>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val violet">3s</span>
                <span>Average Response</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val teal">24/7</span>
                <span>Always Available</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val coral">92%</span>
                <span>Recovery Rate</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val amber">5 min</span>
                <span>Setup Time</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val green">₹0</span>
                <span>Missed Follow-ups</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val violet">10K+</span>
                <span>Leads Captured</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val teal">500+</span>
                <span>Businesses Trust Us</span>
              </div>
              <div className="lp-ticker-item">
                <span className="lp-ticker-val coral">4.9★</span>
                <span>User Rating</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* ════════════════ HOW IT WORKS (BENTO) ════════════════ */}
      <section className="lp-how" id="how-it-works" aria-labelledby="how-heading">
        <div className="lp-w">
          <div className="lp-how-header">
            <span className="lp-eyebrow">The Process</span>
            <h2 className="lp-h2" id="how-heading">How <span className="lp-grad">It Works</span></h2>
            <p className="lp-h2-sub">
              From missed call to qualified lead in under 10 seconds.
            </p>
          </div>

          <div className="lp-bento">
            {[
              {
                n: "01", tag: "Detection",
                title: "Customer Calls, You Miss It",
                desc: "A customer calls your business number. You're with another customer, driving, or simply busy. The call goes unanswered.",
              },
              {
                n: "02", tag: "AI Response",
                title: "AI Responds in 3 Seconds",
                desc: "MissedCall AI instantly sends a personalized WhatsApp message: \"Hi! You just called [Your Business]. How can we help?\"",
                pill: "⚡ AI-Powered",
              },
              {
                n: "03", tag: "Qualification",
                title: "Lead Auto-Qualified",
                desc: "AI asks smart follow-up questions, collects name, service needed, and preferred time — all without you lifting a finger.",
                pill: "🤖 Autonomous",
              },
              {
                n: "04", tag: "Alert",
                title: "You Get a Hot Lead",
                desc: "Once qualified, you get a real-time notification with all details. Just call back a warm, ready-to-convert lead.",
              },
            ].map(({ n, tag, title, desc, pill }) => (
              <div key={n} className="lp-bento-card lp-reveal">
                <div className="lp-bento-num">
                  <div className="lp-bento-num-circle">{n}</div>
                  <span className="lp-bento-tag">{tag}</span>
                </div>
                <h3>{title}</h3>
                <p>{desc}</p>
                {pill && <div className="lp-bento-pill">{pill}</div>}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ════════════════ 3D PIPELINE FLOW VISUAL ════════════════ */}
      <section className="lp-3d-pipeline-section lp-w">
        <div className="lp-feats-header" style={{ marginBottom: "36px" }}>
          <span className="lp-eyebrow">Realtime Automation Flow</span>
          <h2 className="lp-h2">
            The 4-Step <span className="lp-grad">AI Growth Loop</span>
          </h2>
        </div>
        <div className="lp-3d-pipeline-grid">
          <div className="lp-3d-pipe-card">
            <div className="lp-3d-pipe-icon" style={{ borderColor: "rgba(239,68,68,0.4)" }}>📵</div>
            <h4>1. Unanswered Call</h4>
            <p>Customer call triggers Exotel/telephony event hook within 200ms.</p>
          </div>
          <div className="lp-3d-pipe-card">
            <div className="lp-3d-pipe-icon" style={{ borderColor: "rgba(139,92,246,0.4)" }}>💬</div>
            <h4>2. Instant WhatsApp</h4>
            <p>Personalized WhatsApp message reaches the caller in 3 seconds.</p>
          </div>
          <div className="lp-3d-pipe-card">
            <div className="lp-3d-pipe-icon" style={{ borderColor: "rgba(45,212,191,0.4)" }}>🤖</div>
            <h4>3. AI Dialogue</h4>
            <p>Claude / Gemini extracts issue, urgency, location, and preferred time.</p>
          </div>
          <div className="lp-3d-pipe-card">
            <div className="lp-3d-pipe-icon" style={{ borderColor: "rgba(52,211,153,0.4)" }}>📅</div>
            <h4>4. Booked &amp; Synced</h4>
            <p>Confirmed slot synced directly to your calendar &amp; dispatch dashboard.</p>
          </div>
        </div>
      </section>

      {/* ════════════════ FIND NEARBY SERVICES SPOTLIGHT ════════════════ */}
      <section className="lp-feats" style={{ paddingTop: "60px", paddingBottom: "60px" }}>
        <div className="lp-w">
          <div className="lp-feats-header">
            <span className="lp-eyebrow">Interactive Marketplace</span>
            <h2 className="lp-h2">
              Find Verified Local Pros on the <span className="lp-grad">Live Map</span>
            </h2>
            <p className="lp-h2-sub">
              Explore trusted AC repair, electricians, plumbers, and appliances shops with live distance estimation and instant booking.
            </p>
          </div>
          <div className="lp-cta-btns" style={{ justifyContent: "center", marginTop: "20px" }}>
            <Link href="/services" className="lp-btn-main">
              🗺️ Open Interactive Map & Directory →
            </Link>
          </div>
        </div>
      </section>

      {/* ════════════════ FEATURES ════════════════ */}
      <section className="lp-feats" id="features" aria-labelledby="feat-heading">
        <div className="lp-w">
          <div className="lp-feats-header">
            <span className="lp-eyebrow">Capabilities</span>
            <h2 className="lp-h2" id="feat-heading">
              Everything You Need to <span className="lp-grad">Never Miss Revenue</span>
            </h2>
          </div>
          <div className="lp-feats-grid">
            {[
              { ic: "📵", t: "Missed Call Detection",   d: "Automatically detects every missed call from your business number in real-time, day or night." },
              { ic: "💬", t: "WhatsApp Automation",     d: "Instant, personalized responses via WhatsApp — the app every Indian customer already uses." },
              { ic: "🤖", t: "AI Lead Qualification",   d: "Conversational AI asks smart questions, collects details, and scores each lead before you call back." },
              { ic: "📊", t: "Live Dashboard",          d: "All leads, conversations, and revenue metrics in one real-time view — always up to date." },
              { ic: "📅", t: "Appointment Booking",     d: "AI schedules callbacks and service visits directly in the WhatsApp conversation." },
              { ic: "🔒", t: "Enterprise Security",     d: "AES-256 encryption, row-level data isolation, and full DPDP Act 2023 compliance." },
            ].map(({ ic, t, d }) => (
              <div key={t} className="lp-fcard lp-reveal">
                <div className="lp-fcard-ic" aria-hidden="true">{ic}</div>
                <h3>{t}</h3>
                <p>{d}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ════════════════ SECURITY ════════════════ */}
      <section className="lp-sec" id="security" aria-labelledby="sec-heading">
        <div className="lp-w">
          <div className="lp-sec-grid">
            <div className="lp-reveal">
              <span className="lp-eyebrow">Trust &amp; Security</span>
              <h2 className="lp-h2" id="sec-heading" style={{ marginBottom: "18px" }}>
                Your Customer Data is <span className="lp-grad">Fort Knox Safe</span>
              </h2>
              <p style={{ color: "var(--fg2)", fontSize: "16px", marginBottom: "40px", lineHeight: 1.7 }}>
                We handle sensitive customer conversations every day. Our security infrastructure
                is built to the same standards as India&apos;s leading banks and fintechs.
              </p>
              <div className="lp-sec-list">
                {[
                  { ic: "🔐", t: "End-to-End Encryption",  d: "All customer data and conversations are encrypted at rest and in transit using AES-256." },
                  { ic: "🏛️", t: "DPDP Act Compliant",     d: "Fully compliant with India's Digital Personal Data Protection Act 2023." },
                  { ic: "🔑", t: "Row-Level Security",      d: "Businesses can only access their own leads and customer data — never anyone else's." },
                  { ic: "🛡️", t: "No Data Selling",        d: "We never sell or share your customer data with third parties. Period." },
                ].map(({ ic, t, d }) => (
                  <div key={t} className="lp-sec-row">
                    <div className="lp-sec-ic" aria-hidden="true">{ic}</div>
                    <div>
                      <h3>{t}</h3>
                      <p>{d}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
            <div className="lp-shield-scene lp-reveal" aria-hidden="true">
              <div className="lp-shield-obj">
                <div className="lp-sring" />
                <div className="lp-sring" />
                <div className="lp-sring" />
                <div className="lp-sicon">🛡️</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ════════════════ PRICING ════════════════ */}
      <section className="lp-pricing" id="pricing" aria-labelledby="price-heading">
        <div className="lp-w">
          <div className="lp-pricing-header">
            <span className="lp-eyebrow">Simple Pricing</span>
            <h2 className="lp-h2" id="price-heading">
              Plans That <span className="lp-grad">Pay for Themselves</span>
            </h2>
            <p className="lp-h2-sub">
              One recovered customer pays for a month. 14-day free trial on all plans.
            </p>
          </div>

          <div className="lp-pricing-grid">
            {[
              {
                name: "Starter", amt: "2,999", desc: "Perfect for solo technicians and small service businesses just getting started.",
                feats: ["50 missed calls / month","WhatsApp auto-response","Basic lead dashboard","1 business number","Email support"],
                btn: "out", btnText: "Start Free Trial",
              },
              {
                name: "Growth", amt: "6,999", desc: "For growing businesses that need more volume, AI qualification, and priority support.",
                feats: ["200 missed calls / month","AI lead qualification","Live analytics dashboard","Appointment scheduling","3 business numbers","Priority support"],
                btn: "fill", btnText: "Start Free Trial", featured: true,
              },
              {
                name: "Pro", amt: "14,999", desc: "For multi-location businesses and franchises needing custom workflows and SLA.",
                feats: ["Unlimited missed calls","Custom AI workflows","Multi-location dashboard","Dedicated account manager","Custom integrations","SLA guarantee"],
                btn: "out", btnText: "Contact Sales",
              },
            ].map(({ name, amt, desc, feats, btn, btnText, featured }) => (
              <div key={name} className={`lp-pcard lp-reveal${featured ? " featured" : ""}`}>
                <div className="lp-pnm">{name}</div>
                <div className="lp-pamt">
                  <span className="cur">₹</span>
                  <span className="amt">{amt}</span>
                  <span className="per">/mo</span>
                </div>
                <p className="lp-pdesc">{desc}</p>
                <ul className="lp-plist">
                  {feats.map((f) => (
                    <li key={f}><span className="ck">✓</span>{f}</li>
                  ))}
                </ul>
                <Link href={btnText === "Contact Sales" ? "/pricing" : "/signup"}>
                  <button className={`lp-pbtn ${btn}`}>{btnText}</button>
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ════════════════ CTA BANNER ════════════════ */}
      <div className="lp-cta-banner">
        <div className="lp-w">
          <div className="lp-cta-inner lp-reveal">
            <h2 className="lp-h2">
              Ready to <span className="lp-grad">Stop Losing Leads?</span>
            </h2>
            <p>Register your business in 5 minutes. No credit card required.</p>
            <div className="lp-cta-btns">
              <Link href="/signup" className="lp-btn-main">🚀 Start 14-Day Free Trial</Link>
              <Link href="/login" className="lp-btn-ghost">Business Login →</Link>
            </div>
          </div>
        </div>
      </div>

      {/* ════════════════ FOOTER ════════════════ */}
      <footer className="lp-footer" aria-label="Site footer">
        <div className="lp-w">
          <div className="lp-footer-row">
            <div className="lp-nav-logo">
              <div className="lp-nav-mark" style={{ width: "30px", height: "30px", fontSize: "13px", borderRadius: "9px" }} aria-hidden="true">📞</div>
              <span className="lp-nav-name" style={{ fontSize: "15px" }}>MissedCall<span> AI</span></span>
            </div>
            <nav className="lp-footer-links" aria-label="Footer links">
              <Link href="/services">Find Services</Link>
              <Link href="/pricing">Pricing</Link>
              <Link href="/privacy">Privacy</Link>
              <Link href="/terms">Terms</Link>
              <Link href="/login">Business Login</Link>
            </nav>
            <span className="lp-footer-copy">© 2025 MissedCall AI · Made with ♥ in India</span>
          </div>
        </div>
      </footer>
    </>
  );
}

