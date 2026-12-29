import type { Site } from './main'
import { Contact, Part, Text } from './Text'

export function Terms({ site }: { site: Site }) {
  const we = site.seller || 'the company that runs ClipForge (not named yet)'
  return (
    <Text title="Terms" site={site}>
      <Part title="What this is about">
        <p>These terms are between you, or the business you act for, and {we}. They cover the use of ClipForge: making clips from long videos, getting them approved, posting them, and reporting on them. ClipForge is for businesses.</p>
      </Part>
      <Part title="Your account">
        <p>Give true details, keep your password to yourself, and tell us when someone else got in. The owner of a workspace decides who works in it, and answers for what they do there.</p>
      </Part>
      <Part title="Your videos stay yours" id="rights">
        <ul>
          <li>You keep all rights to what you upload and make. You allow us only what is needed to do the work you ask for.</li>
          <li>You may only upload videos, music, fonts and logos that you have the right to use, and post only to accounts whose owners agreed to it. ClipForge asks you to confirm this for each client.</li>
          <li>The hints that ClipForge gives before a clip goes out are reminders. They are no legal check, and they don't clear any rights.</li>
          <li>If someone tells us that a video breaks their rights, we may block it, and we tell you why.</li>
        </ul>
      </Part>
      <Part title="What is not allowed">
        <p>Breaking the law or the rules of the platforms you post to, harming or deceiving people, breaking into ClipForge or the data of others, putting so much load on it that others suffer, and selling access to it as your own product.</p>
      </Part>
      <Part title="Platforms and AI">
        <p>YouTube, Instagram, Facebook, TikTok and Google Drive have terms of their own. By using YouTube through ClipForge you agree to the <a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener noreferrer">YouTube Terms of Service</a>. The platforms can change, limit or refuse things at any time, and we have no say in that.</p>
        <p>What AI suggests can be wrong. A person has to look at it before it goes out.</p>
      </Part>
      <Part title="Prices and payment" id="payment">
        <ul>
          <li>The prices are on the page “Billing” in your workspace{site.selling && ', and on our front page'}. Tax is added where the law asks for it, and it is shown before you pay.</li>
          {site.trial_days > 0 && <li>Your first workspace is free for {site.trial_days} days. We ask for no card for that, and nothing is charged by itself at the end.</li>}
          <li>A plan is paid monthly in advance and goes on until you cancel it. You can cancel at any time, and use what is paid to its end.</li>
          <li>A larger plan starts at once, and you pay the difference for the rest of the month. A smaller one starts when the paid month is over.</li>
          <li>We don't pay back months that have begun, unless something was charged by mistake or the law asks for it.</li>
          <li>When a payment fails, you have 7 days. After that the workspace is paused: you can see and download everything, but add nothing until it is paid.</li>
          <li>We tell you about a new price at least 30 days before it counts for you.</li>
        </ul>
      </Part>
      <Part title="The end">
        <p>You can delete your workspace at any time under “Settings”, “Your data”, and download everything before. We can end the agreement with 30 days' notice, or at once if you break these terms badly.</p>
      </Part>
      <Part title="What we answer for">
        <p>We work with care, but we can't promise that ClipForge always runs, or that clips reach a certain number of people. Keep your original videos: ClipForge deletes them after some time and is no backup.</p>
        <p>We answer in full for intent and gross negligence, and wherever the law doesn't let us limit it. Otherwise we answer for at most what you paid us in the 12 months before.</p>
      </Part>
      <Part title="The rest">
        <p>If we change these terms, we send you an email at least 30 days before. If you don't agree, you can cancel until then. The law of India applies.</p>
        <p>Questions: <Contact site={site} />.</p>
      </Part>
    </Text>
  )
}
