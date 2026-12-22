import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Building2, Truck, ShieldCheck, Route as RouteIcon, AlertTriangle, BarChart3,
  ChevronDown, ArrowRight, Menu, X, Sun, Moon, Cpu, Map as MapIcon, Database,
  ClipboardCheck, Scale,
} from 'lucide-react'
import { RouteMindLogo } from '../components/RouteMindLogo'
import heroPhoto from '../assets/logistics-hero.webp'
import workspacePreview from '../assets/workspace-preview.webp'
import { useTheme } from '../context/ThemeContext'

const CAPABILITIES = [
  {
    icon: Building2,
    title: 'Connected depots',
    desc: 'Coordinate vehicles, orders, and eligibility rules across multiple independent warehouses from a single workspace.',
  },
  {
    icon: RouteIcon,
    title: 'Smarter routes',
    desc: 'Solve multi-depot capacitated vehicle routing with Google OR-Tools while strictly preventing overloading and duplicates.',
  },
  {
    icon: Truck,
    title: 'Adaptive fleet',
    desc: 'Manage owned, leased, and spot vehicles with pre-dispatch replanning and post-dispatch cargo handover protocols.',
  },
]

const FEATURES = [
  {
    icon: RouteIcon,
    title: 'OR-Tools MD-CVRP Engine',
    desc: 'Assigns depot-specific start and end nodes, scaled weight capacity dimensions, cargo compatibility, and Guided Local Search.',
  },
  {
    icon: ShieldCheck,
    title: 'Company Data Isolation',
    desc: 'Every workspace is partitioned by authenticated company_id on the backend with HttpOnly cookies and CSRF verification.',
  },
  {
    icon: AlertTriangle,
    title: 'Dynamic Breakdown Recovery',
    desc: 'Preserves completed deliveries, replans pending freight around unavailable trucks, and requires physical handover confirmation.',
  },
  {
    icon: ClipboardCheck,
    title: 'Driver Workflow & Inspections',
    desc: 'Mobile-friendly stop sequence enforcing dispatched, in-transit, and completed states alongside GridFS inspection photos.',
  },
  {
    icon: Scale,
    title: 'Provider Comparison',
    desc: 'Compare RouteMind routes against baseline calculations and entered provider quotations on identical requirements.',
  },
  {
    icon: BarChart3,
    title: 'Comparable Baseline Reports',
    desc: 'Compares OR-Tools directly against a capacity-aware Nearest-Neighbour baseline and suppresses savings when order sets differ.',
  },
]

const STEPS = [
  { num: '01', title: 'Configure depots & fleet', desc: 'Pin warehouses on OpenStreetMap and register owned, leased, or spot vehicles with driver assignments.' },
  { num: '02', title: 'Import & validate orders', desc: 'Upload CSV manifests with row-level coordinate, weight, duplicate, and prohibited-cargo validation.' },
  { num: '03', title: 'Preview & confirm routes', desc: 'Run Google OR-Tools with mandatory capacity and home-depot rules, then save verified plans with version checks.' },
  { num: '04', title: 'Dispatch, deliver & report', desc: 'Re-verify before dispatch, confirm deliveries with OTP, recover breakdowns, and export CSV or PDF reports.' },
]

const FAQS = [
  {
    q: 'How does RouteMind optimize deliveries across multiple warehouses?',
    a: 'RouteMind models your active depots, fleet capacities, and delivery orders as a Multi-Depot Capacitated Vehicle Routing Problem (MD-CVRP) solved via Google OR-Tools using Guided Local Search. Every route starts and ends at its assigned warehouse.',
  },
  {
    q: 'What happens if the road routing service (OSRM) is unavailable?',
    a: 'RouteMind switches automatically to a clearly labelled Haversine estimated-road distance fallback (× 1.28 urban circuity factor) with a short cache TTL so road routing is retried once OSRM recovers. Estimated distances are never presented as actual road distances.',
  },
  {
    q: 'Are optimization savings calculated honestly?',
    a: 'Yes. OR-Tools plans are compared against a capacity-aware Nearest-Neighbour baseline using identical inputs and constraints. When covered order ID sets differ, savings percentages are suppressed and explained explicitly.',
  },
  {
    q: 'How is company confidentiality enforced?',
    a: 'All database queries and GridFS photo downloads derive company_id and warehouse assignments strictly from the authenticated server-side session token, never from request parameters sent by the browser.',
  },
]

export default function LandingPage() {
  const { dark, toggleTheme } = useTheme()
  const [openFaq, setOpenFaq] = useState(0)
  const [mobileMenu, setMobileMenu] = useState(false)

  return (
    <div className="min-h-screen bg-[var(--rm-bg)] text-[var(--rm-text)] flex flex-col">
      {/* Minimal Editorial Header */}
      <header className="sticky top-0 z-40 bg-[var(--rm-bg)]/95 backdrop-blur border-b border-[var(--rm-border)]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
          <a href="#home" aria-label="RouteMind home" className="shrink-0">
            <RouteMindLogo size={30} />
          </a>

          <nav className="hidden md:flex items-center gap-8 text-sm font-medium text-[var(--rm-text-muted)]" aria-label="Main navigation">
            <a href="#home" className="hover:text-[var(--rm-text)] transition-colors">Home</a>
            <a href="#features" className="hover:text-[var(--rm-text)] transition-colors">Features</a>
            <a href="#how" className="hover:text-[var(--rm-text)] transition-colors">How It Works</a>
            <a href="#faq" className="hover:text-[var(--rm-text)] transition-colors">FAQ</a>
          </nav>

          <div className="hidden md:flex items-center gap-2.5">
            <button
              onClick={toggleTheme}
              aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)] transition"
            >
              {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <Link to="/login" className="rm-btn-secondary py-2 px-4 text-sm">Sign In</Link>
            <Link to="/register" className="rm-btn-primary py-2 px-4 text-sm">Register Company</Link>
          </div>

          <div className="flex md:hidden items-center gap-2">
            <button
              onClick={toggleTheme}
              aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
              className="p-2 rounded-lg text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)]"
            >
              {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <button
              onClick={() => setMobileMenu((m) => !m)}
              aria-label={mobileMenu ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={mobileMenu}
              className="p-2 rounded-lg text-[var(--rm-text)] hover:bg-[var(--rm-surface-alt)]"
            >
              {mobileMenu ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>

        {mobileMenu && (
          <div className="md:hidden border-t border-[var(--rm-border)] bg-[var(--rm-surface)] px-4 py-4 space-y-2">
            <a href="#home" onClick={() => setMobileMenu(false)} className="block py-2 text-sm font-semibold text-[var(--rm-text)]">Home</a>
            <a href="#features" onClick={() => setMobileMenu(false)} className="block py-2 text-sm font-semibold text-[var(--rm-text)]">Features</a>
            <a href="#how" onClick={() => setMobileMenu(false)} className="block py-2 text-sm font-semibold text-[var(--rm-text)]">How It Works</a>
            <a href="#faq" onClick={() => setMobileMenu(false)} className="block py-2 text-sm font-semibold text-[var(--rm-text)]">FAQ</a>
            <div className="pt-3 border-t border-[var(--rm-border)] flex flex-col gap-2">
              <Link to="/login" onClick={() => setMobileMenu(false)} className="rm-btn-secondary w-full py-2.5">Sign In</Link>
              <Link to="/register" onClick={() => setMobileMenu(false)} className="rm-btn-primary w-full py-2.5">Register Company</Link>
            </div>
          </div>
        )}
      </header>

      {/* Editorial Split-Screen Photographic Hero */}
      <section id="home" className="max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 pt-10 pb-16 lg:pt-16 lg:pb-20">
        <div className="grid lg:grid-cols-12 gap-10 lg:gap-12 items-center">
          <div className="lg:col-span-5 space-y-6">
            <p className="text-[11px] font-bold tracking-[0.2em] uppercase text-[var(--rm-accent)]">
              Intelligent Transportation
            </p>
            <h1 className="font-serif text-5xl sm:text-6xl font-medium tracking-tight leading-[1.06] text-[var(--rm-text)]">
              Deliver more.
              <br />
              Travel less.
            </h1>
            <p className="text-base sm:text-lg text-[var(--rm-text-muted)] leading-relaxed max-w-md">
              Intelligent route planning for connected warehouses, efficient fleets and better deliveries.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link to="/register" className="rm-btn-primary px-6 py-3 text-sm">
                Get Started <ArrowRight className="w-4 h-4" />
              </Link>
              <Link to="/login" className="rm-btn-secondary px-6 py-3 text-sm">
                Sign In
              </Link>
            </div>
          </div>

          <div className="lg:col-span-7">
            <figure className="overflow-hidden rounded-2xl border border-[var(--rm-border)] bg-[var(--rm-surface-alt)] shadow-soft">
              <img
                src={heroPhoto}
                alt="Aerial view of a white commercial freight truck travelling along a winding coastal highway bordered by muted green hills and ocean"
                width={1344}
                height={756}
                className="w-full h-[280px] sm:h-[380px] lg:h-[460px] object-cover object-center block"
              />
            </figure>
          </div>
        </div>

        {/* Core Capabilities */}
        <div className="mt-16 pt-12 border-t border-[var(--rm-border)] grid md:grid-cols-3 gap-8 lg:gap-12">
          {CAPABILITIES.map((c) => (
            <div key={c.title} className="space-y-3">
              <div className="w-10 h-10 rounded-lg bg-[var(--rm-surface)] border border-[var(--rm-border)] text-[var(--rm-primary)] flex items-center justify-center">
                <c.icon className="w-5 h-5" />
              </div>
              <h2 className="text-lg font-bold text-[var(--rm-text)]">{c.title}</h2>
              <p className="text-sm text-[var(--rm-text-muted)] leading-relaxed">{c.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Main Platform Features */}
      <section id="features" className="bg-[var(--rm-surface)] border-y border-[var(--rm-border)] py-16 lg:py-20">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl mb-12 space-y-2">
            <p className="text-[11px] font-bold tracking-[0.18em] uppercase text-[var(--rm-accent)]">Platform Capabilities</p>
            <h2 className="font-serif text-3xl sm:text-4xl font-medium text-[var(--rm-text)]">
              Designed for operational clarity
            </h2>
            <p className="text-sm sm:text-base text-[var(--rm-text-muted)]">
              Actual Google OR-Tools optimization, MongoDB persistence, strict role permissions, and verifiable baseline comparisons.
            </p>
          </div>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {FEATURES.map((f) => (
              <div key={f.title} className="p-6 rounded-xl border border-[var(--rm-border)] bg-[var(--rm-bg)] space-y-3">
                <div className="w-9 h-9 rounded-lg bg-[var(--rm-surface)] border border-[var(--rm-border)] text-[var(--rm-primary)] flex items-center justify-center">
                  <f.icon className="w-4 h-4" />
                </div>
                <h3 className="text-base font-bold text-[var(--rm-text)]">{f.title}</h3>
                <p className="text-sm text-[var(--rm-text-muted)] leading-relaxed">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* How RouteMind Works */}
      <section id="how" className="max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-16 lg:py-20">
        <div className="max-w-2xl mb-12 space-y-2">
          <p className="text-[11px] font-bold tracking-[0.18em] uppercase text-[var(--rm-accent)]">Workflow</p>
          <h2 className="font-serif text-3xl sm:text-4xl font-medium text-[var(--rm-text)]">
            How RouteMind works
          </h2>
          <p className="text-sm sm:text-base text-[var(--rm-text-muted)]">
            One continuous operational pipeline from manifest upload to delivery report.
          </p>
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {STEPS.map((s) => (
            <div key={s.num} className="rm-card p-6 space-y-3">
              <div className="font-serif text-2xl text-[var(--rm-accent)]">{s.num}</div>
              <h3 className="text-base font-bold text-[var(--rm-text)]">{s.title}</h3>
              <p className="text-sm text-[var(--rm-text-muted)] leading-relaxed">{s.desc}</p>
            </div>
          ))}
        </div>

        {/* Open-Source Foundation Strip */}
        <div className="mt-14 rm-card p-6 sm:p-8 flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div>
            <h3 className="text-lg font-bold text-[var(--rm-text)]">Built on transparent open-source technology</h3>
            <p className="text-sm text-[var(--rm-text-muted)] mt-1">
              Operational records start empty with a single permanent Admin account. Warehouse Managers and Drivers register independently for Admin verification and approval.
            </p>
          </div>
          <div className="flex flex-wrap gap-2.5">
            {[
              { icon: Cpu, label: 'Google OR-Tools' },
              { icon: MapIcon, label: 'OSRM & OpenStreetMap' },
              { icon: Database, label: 'MongoDB & GridFS' },
            ].map((t) => (
              <span
                key={t.label}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-[var(--rm-bg)] border border-[var(--rm-border)] text-xs font-semibold text-[var(--rm-text)]"
              >
                <t.icon className="w-3.5 h-3.5 text-[var(--rm-accent)]" /> {t.label}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* Real Application Workspace Preview (Sample Visakhapatnam Dataset) */}
      <section className="bg-[var(--rm-surface)] border-y border-[var(--rm-border)] py-16 lg:py-20">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 grid lg:grid-cols-12 gap-10 items-center">
          <div className="lg:col-span-5 space-y-4">
            <p className="text-[11px] font-bold tracking-[0.18em] uppercase text-[var(--rm-accent)]">Live Workspace Preview</p>
            <h2 className="font-serif text-3xl sm:text-4xl font-medium text-[var(--rm-text)]">
              Inspect every route before dispatch
            </h2>
            <p className="text-sm sm:text-base text-[var(--rm-text-muted)] leading-relaxed">
              Launch the interactive Visakhapatnam demonstration workspace to preview multi-depot routes, inspect vehicle capacities, simulate breakdowns, and download calculated CSV and PDF reports.
            </p>
            <div className="pt-2">
              <Link to="/register" className="rm-btn-primary px-5 py-2.5">
                Register Warehouse Manager or Driver <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </div>
          <div className="lg:col-span-7 space-y-3">
            <figure className="rounded-xl overflow-hidden border border-[var(--rm-border)] bg-[var(--rm-bg)] shadow-soft">
              <img
                src={workspacePreview}
                alt="RouteMind interactive multi-depot route optimization screen showing 6 vehicles and 50 Visakhapatnam orders solved with Google OR-Tools and OSRM road distances"
                width={1280}
                height={800}
                loading="lazy"
                className="w-full h-auto block"
              />
            </figure>
            <p className="text-xs text-[var(--rm-text-muted)]">
              Interface preview of Google OR-Tools route optimization and OSRM road geometry. Your workspace starts clean with zero sample operational records.
            </p>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section id="faq" className="max-w-3xl w-full mx-auto px-4 sm:px-6 py-16 lg:py-20">
        <div className="text-center mb-10 space-y-2">
          <p className="text-[11px] font-bold tracking-[0.18em] uppercase text-[var(--rm-accent)]">FAQ</p>
          <h2 className="font-serif text-3xl sm:text-4xl font-medium text-[var(--rm-text)]">Common questions</h2>
        </div>
        <div className="divide-y divide-[var(--rm-border)] border-y border-[var(--rm-border)]">
          {FAQS.map((f, idx) => (
            <div key={f.q}>
              <button
                onClick={() => setOpenFaq(openFaq === idx ? -1 : idx)}
                aria-expanded={openFaq === idx}
                className="w-full py-5 text-left flex items-center justify-between gap-4 font-semibold text-sm sm:text-base text-[var(--rm-text)]"
              >
                <span>{f.q}</span>
                <ChevronDown className={`w-4 h-4 shrink-0 text-[var(--rm-text-muted)] transition-transform ${openFaq === idx ? 'rotate-180' : ''}`} />
              </button>
              {openFaq === idx && (
                <p className="pb-5 text-sm text-[var(--rm-text-muted)] leading-relaxed">{f.a}</p>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Final Calm CTA */}
      <section className="max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 pb-16">
        <div className="rounded-2xl bg-[#203B32] text-[#F1F4F0] px-6 sm:px-12 py-12 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2 max-w-xl">
            <h2 className="font-serif text-3xl sm:text-4xl font-medium">Ready to plan smarter routes?</h2>
            <p className="text-sm text-[#AAB8B0]">
              Register as a Warehouse Manager or Driver to request access to RouteMind.
            </p>
          </div>
          <div className="flex flex-wrap gap-3 shrink-0">
            <Link to="/register" className="inline-flex items-center justify-center gap-2 rounded-lg bg-[#F7F7F2] text-[#203B32] hover:bg-white font-semibold px-5 py-2.5 text-sm transition">
              Get Started <ArrowRight className="w-4 h-4" />
            </Link>
            <Link to="/login" className="inline-flex items-center justify-center gap-2 rounded-lg border border-white/25 text-[#F1F4F0] hover:bg-white/10 font-semibold px-5 py-2.5 text-sm transition">
              Sign In
            </Link>
          </div>
        </div>
      </section>

      {/* Minimal Professional Footer */}
      <footer className="bg-[#111815] text-[#AAB8B0] py-10 mt-auto">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex flex-col items-center sm:items-start gap-1.5">
            <RouteMindLogo size={26} light />
            <p className="text-xs text-[#AAB8B0]">PS-TRANS-03 · Every delivery. Smarter routes. Lower costs.</p>
          </div>
          <div className="text-xs text-[#AAB8B0] text-center sm:text-right">
            Map data © OpenStreetMap contributors · Routing via OSRM with labelled fallback
          </div>
        </div>
      </footer>
    </div>
  )
}
