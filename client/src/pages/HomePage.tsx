import { Link } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { Logo, Button } from '../components/ui'
import { useTheme } from '../lib/theme'
import { useAuth } from '../lib/auth'

const features = [
  ['Every answer points to the page, paragraph, and line.', 'No more “see the handbook.” Anyone can open the original and confirm the wording in a single click.'],
  ['Says so when it doesn’t know', 'If the answer isn’t in your policies, PolicyDesk declines to guess and flags the question.'],
  ['Search that gets the intent', 'Finds the right clause even when the question is worded loosely or the policy is dated.'],
  ['Compliance review queue', 'Unresolved or flagged questions land with your compliance admin, who can answer once and update the source.'],
  ['Bring everything in at once', 'Upload PDFs, DOCX, and Markdown in bulk. Nested sections and tables keep their structure.'],
]
const steps = [['Upload your documents', 'Add handbooks, IT requirements, and regulatory policies directly or sync from a shared drive.'], ['Ask naturally', 'Your team asks in Slack, Teams, or the PolicyDesk web app, in their own words.'], ['Read with proof', 'The answer arrives with the cited passage highlighted in the original PDF.']]
const security = [['SAML single sign-on', 'Use your identity provider and set granular permissions.'], ['Regional hosting', 'Keep your data in US or EU clusters.'], ['Your data stays yours', 'Encrypted, and never used to train models.'], ['Full audit trail', 'Every question, answer, and document change is logged.']]

export default function HomePage() {
  const { dark, toggle } = useTheme()
  const { user } = useAuth()
  const [lit, setLit] = useState(false)
  useEffect(() => { const t = setTimeout(() => setLit(true), 900); return () => clearTimeout(t) }, [])
  const wrap = 'mx-auto max-w-[1160px] px-7'
  const h2 = 'max-w-[16ch] text-[clamp(32px,4vw,50px)] leading-[1.06]'
  return (
    <div>
      <nav className="sticky top-0 z-20 border-b border-line bg-bg/90 backdrop-blur">
        <div className={`${wrap} flex h-[68px] items-center gap-9`}>
          <Logo />
          <div className="hidden gap-6 text-[15px] text-muted md:flex">{[['Product', '#features'], ['Source viewer', '#viewer'], ['Security', '#security'], ['Health', '/health']].map(([l, h]) => h.startsWith('/') ? <Link key={l} to={h} className="hover:text-ink">{l}</Link> : <a key={l} href={h} className="hover:text-ink">{l}</a>)}</div>
          <span className="flex-1" />
          <Link to={user ? '/chat' : '/login'}><Button className="hidden sm:inline-flex">{user ? 'Open app' : 'Sign in'}</Button></Link>
          <Link to="/login"><Button variant="primary">Start free trial</Button></Link>
          <Button className="!h-10 !w-10 !rounded-full !p-0" onClick={toggle} aria-label="Toggle dark mode">{dark ? '☀' : '◐'}</Button>
        </div>
      </nav>

      <header className="pb-24 pt-[72px]"><div className={`${wrap} grid items-center gap-14 lg:grid-cols-[5fr_7fr]`}>
        <div>
          <h1 className="text-[clamp(44px,6.4vw,78px)] leading-[1.04]">Policy answers you can verify.</h1>
          <p className="mb-8 mt-6 max-w-[30em] text-xl text-muted">Your team asks in plain language. PolicyDesk answers from your own handbooks and shows the exact page and line it came from.</p>
          <div className="flex flex-wrap gap-3"><Link to="/login"><Button variant="primary" className="!py-3">Start free trial</Button></Link><a href="#viewer"><Button className="!py-3">See it in action</Button></a></div>
          <p className="mt-5 text-sm text-muted">Version 2.0 is live. Works with PDF, DOCX, and Markdown.</p>
        </div>
        <div className="grid overflow-hidden rounded-3xl border border-line bg-surface shadow-lift md:grid-cols-2">
          <div className="min-h-[430px] p-6">
            <div className="mb-[18px] flex gap-1.5">{[0, 1, 2].map((i) => <i key={i} className="h-[9px] w-[9px] rounded-full bg-line" />)}</div>
            <div className="mb-3.5 rounded-2xl rounded-bl bg-bg px-3.5 py-3 text-sm">Can our engineers use personal GitHub accounts?</div>
            <p className="text-sm leading-[1.55]"><b>No.</b> Personal GitHub accounts can’t be used for any company-owned repository. Work must go through your managed organization account.</p>
            <button onClick={() => { setLit(false); setTimeout(() => setLit(true), 250) }} className={`mt-3.5 rounded-full border px-3 py-1.5 text-[12.5px] font-semibold ${lit ? 'border-transparent bg-brand text-brand-ink' : 'border-line bg-surface text-brand'}`}>InfoSec Policy, page 14</button>
          </div>
          <div className="relative min-h-[430px] border-line bg-bg/60 p-6 md:border-l">
            <div className="mb-3.5 flex justify-between text-[12.5px] font-semibold text-muted"><span>InfoSec Policy.pdf</span><span>Page 14 of 62</span></div>
            <div className="my-2 h-[7px] rounded bg-line" /><div className="my-2 h-[7px] w-[86%] rounded bg-line" />
            <p className="my-3 text-[12.5px] leading-[1.7] text-muted">4.3 Source code access. <mark className="rounded-sm px-[3px] text-hl-ink transition-[background-size] duration-500" style={{ backgroundImage: 'linear-gradient(rgb(var(--hl)),rgb(var(--hl)))', backgroundRepeat: 'no-repeat', backgroundSize: lit ? '100% 100%' : '0 100%', backgroundColor: 'transparent', color: lit ? undefined : 'inherit' }}>Personal accounts on public code-hosting services must not be used for company-owned repositories.</mark> All engineering work is performed under the managed organization account.</p>
            <div className="my-2 h-[7px] rounded bg-line" />
            <span className="absolute bottom-3.5 right-3.5 rounded-full bg-ink px-2.5 py-1 text-xs font-semibold text-bg">Lines 22 to 24</span>
          </div>
        </div>
      </div></header>

      <section id="features" className="py-16"><div className={wrap}>
        <div className="mb-12 flex flex-wrap items-end justify-between gap-10"><h2 className={h2}>Answers that hold up in an audit.</h2><p className="max-w-[30em] text-muted">Every response is built from your documents, linked to its source, and routed to a person when the documents don’t say.</p></div>
        <div className="grid gap-[18px] md:grid-cols-6">
          <div className="flex flex-col gap-3 rounded-2xl bg-brand p-[30px] text-brand-ink md:col-span-4 md:row-span-2">
            <h3 className="max-w-[14em] text-[34px] leading-[1.1]">{features[0][0]}</h3><p className="opacity-80">{features[0][1]}</p>
            <div className="mt-auto rounded-2xl bg-surface p-5 text-ink"><small className="mb-1.5 block text-[13px] font-semibold text-muted">Travel and expenses, page 9</small>Meals are reimbursed up to the daily limit when <mark className="hl">itemized receipts are submitted within 30 days</mark> of travel.</div>
          </div>
          {features.slice(1).map(([t, d], i) => (
            <div key={t} className={`flex flex-col gap-3 rounded-2xl border border-line bg-surface p-[30px] ${i < 2 ? 'md:col-span-2' : 'md:col-span-3'}`}><h3 className="text-[22px]">{t}</h3><p className="text-muted">{d}</p></div>
          ))}
        </div>
      </div></section>

      <section className="py-24"><div className={wrap}>
        <h2 className={`${h2} mb-12`}>From upload to verified answer.</h2>
        <div className="grid border-t-2 border-ink md:grid-cols-3">{steps.map(([t, d], i) => (
          <div key={t} className="relative pb-7 pr-8 pt-7"><span className="absolute -top-2 left-0 h-3.5 w-3.5 rounded-full border-2 border-ink bg-hl" />
            <span className="mb-2.5 mt-1.5 block text-sm font-semibold text-brand">Step {i + 1}</span><h3 className="text-[22px]">{t}</h3><p className="mt-2 text-muted">{d}</p></div>))}</div>
      </div></section>

      <div id="viewer" className="mx-3 rounded-3xl bg-[#12195C] text-[#EEF0FF] sm:mx-7"><div className={`${wrap} grid items-center gap-[60px] py-[84px] lg:grid-cols-[5fr_6fr]`}>
        <div><h2 className="max-w-[12ch] text-[clamp(32px,4vw,50px)] leading-[1.06]">Open the cited page, not just a link.</h2>
          <p className="mt-5 text-[#A9B0E6]">A link helps. Context is better. The side-by-side viewer opens at the exact highlight so you can check the details in seconds.</p>
          <ul className="mt-7 grid gap-3.5">{['Context-aware side panel', 'Highlighted passages that match the answer', 'Switch between the original and a clean web view'].map((x) => <li key={x} className="flex items-start gap-3"><span className="mt-2.5 h-2 w-[18px] flex-none rounded-sm bg-hl" />{x}</li>)}</ul></div>
        <div className="rounded-[18px] bg-[#F6F7FC] p-[26px] text-[13.5px] leading-[1.75] text-[#1B2140] shadow-2xl">
          <div className="mb-[18px] flex gap-1.5 text-[12.5px] font-semibold"><span className="rounded-full bg-[#12195C] px-3 py-1.5 text-white">Original</span><span className="rounded-full bg-[#E4E7F5] px-3 py-1.5 text-[#53607E]">Web view</span></div>
          <span className="text-[#8A93B5]">7.2 Data classification</span><br />Confidential data is stored only in approved systems.<br />
          <span className="text-[#8A93B5]">7.3 Data transfer</span><br /><mark className="hl">Customer data may not leave the EU region without written approval from the privacy office.</mark> Approval requests are logged and reviewed quarterly.</div>
      </div></div>

      <section id="security" className="py-24"><div className={wrap}>
        <h2 className={`${h2} mb-12`}>Security built in from day one.</h2>
        <div className="grid gap-9 sm:grid-cols-2 lg:grid-cols-4">{security.map(([t, d]) => <div key={t} className="border-t border-line pt-5"><h3 className="mb-2 text-[19px]">{t}</h3><p className="text-muted">{d}</p></div>)}</div>
      </div></section>

      <div className="mx-3 rounded-3xl bg-ink px-7 py-[84px] text-center text-bg sm:mx-7">
        <h2 className="mx-auto mb-[18px] max-w-[15ch] text-[clamp(32px,4vw,50px)] leading-[1.06]">Give your team answers they can trust.</h2>
        <p className="mb-8 opacity-70">Set up your workspace in minutes. No credit card needed.</p>
        <div className="flex flex-wrap justify-center gap-3"><Link to="/login"><Button variant="hl">Start free trial</Button></Link><Link to="/login"><Button className="!border-bg/30 !bg-transparent !text-bg">Sign in</Button></Link></div>
      </div>
      <footer className={`${wrap} flex flex-wrap items-center justify-between gap-7 py-14 text-sm text-muted`}><Logo /><span>Product · Security · Compliance · Pricing</span><span>© 2026 PolicyDesk, Inc.</span></footer>
    </div>
  )
}
