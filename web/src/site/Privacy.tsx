import type { Site } from './main'
import { Contact, Part, Text } from './Text'

const away = { target: '_blank', rel: 'noopener noreferrer' }

/** It has to stay true: whoever changes what ClipForge stores or sends, changes this page too. */
export function Privacy({ site }: { site: Site }) {
  const we = site.seller || 'The company that runs ClipForge (not named yet)'
  return (
    <Text title="Privacy" site={site}>
      <Part title="Who is responsible">
        <p>{we} runs ClipForge{site.address && `, ${site.address.replaceAll('\n', ', ')}`}. Questions, wishes and complaints about your data: <Contact site={site} />.</p>
        <p>For your account we decide what happens with your data. For the videos, clients and people that an agency brings into its workspace, the agency decides, and we only do what it asks through ClipForge.</p>
      </Part>
      <Part title="What we store">
        <ul>
          <li><strong className="text-text">Your account:</strong> name, email, a scrambled form of your password, and for each device where you are signed in its internet address and browser.</li>
          <li><strong className="text-text">What your workspace makes:</strong> clients, brands, videos, what is said in them, clips, comments, approvals, plans and reports.</li>
          <li><strong className="text-text">People of your clients</strong> who approve clips or get reports: their name, email, decisions and comments.</li>
          <li><strong className="text-text">Permissions</strong> for YouTube, Instagram, Facebook, TikTok and Google Drive, and keys for AI providers. They are stored encrypted, and nobody can read them on a page.</li>
          <li><strong className="text-text">Numbers of your posts</strong> that the platforms give us, such as views and likes.</li>
          <li><strong className="text-text">An activity log</strong> of who did what in a workspace.</li>
          <li><strong className="text-text">A technical log</strong> of the requests to our server, with their internet address, to find mistakes and attacks.</li>
          <li><strong className="text-text">Payments:</strong> plan, invoice address and invoices. Card and bank details go only to the payment company. We never see them.</li>
        </ul>
      </Part>
      <Part title="What we use it for">
        <p>To do what you ask ClipForge for, to keep it safe, to send you the emails you chose, and to keep the invoices that the law asks for. We don't sell data, show no advertising, and don't use your videos to train AI models. There are two cookies, and both are needed: one keeps you signed in, and one remembers that a person of a client has confirmed their email before approving clips. Neither follows you anywhere.</p>
      </Part>
      <Part title="Who else gets data">
        <ul>
          <li>The hosting, storage and email companies that ClipForge runs on.</li>
          <li>Razorpay, for payments.</li>
          <li>The AI provider that a workspace chooses, with that workspace's own key. It gets what is said in a video, not the video itself.</li>
          <li>The platforms you connect, when you post something there or ask for its numbers.</li>
          <li>The service Have I Been Pwned, to refuse passwords that were stolen elsewhere. It gets five characters of a scrambled password, which say nothing about yours.</li>
        </ul>
      </Part>
      <Part title="YouTube, Google, Meta and TikTok" id="platforms">
        <p>ClipForge uses the YouTube API Services. With YouTube, the <a href="https://www.youtube.com/t/terms" {...away}>YouTube Terms of Service</a> and the <a href="https://policies.google.com/privacy" {...away}>Google Privacy Policy</a> apply too.</p>
        <p>We read the name and the numbers of the channels you connect, and the files you pick in Google Drive. We post only what you plan. ClipForge's use of information received from Google APIs keeps to the <a href="https://developers.google.com/terms/api-services-user-data-policy" {...away}>Google API Services User Data Policy</a>, including the Limited Use requirements.</p>
        <p>You can take a permission back at any time: with “Disconnect” in ClipForge, and at the platform itself, in <a href="https://security.google.com/settings/security/permissions" {...away}>your Google account</a>, in Facebook's settings under “Business integrations”, or in TikTok's settings under “Security and permissions”. After Disconnect our copy is deleted at once.</p>
      </Part>
      <Part title="How long we keep it" id="delete">
        <ul>
          <li>Original videos: as long as your workspace chooses, 90 days unless it changes that.</li>
          <li>Clips and everything else: until someone deletes them, their client or the workspace.</li>
          <li>A deleted workspace: 30 days, so that its owners can bring it back. Then its data, files and permissions are erased for good.</li>
          <li>A deleted account: erased at once. What you made in an agency's workspace stays there, and its activity log still names you.</li>
          <li>An account whose email was never confirmed, and a sign-in that has ended: 7 days at most. Links to confirm an email or set a new password: deleted within a day of their end.</li>
          <li>The technical log: until newer entries take its place. It has a fixed size.</li>
          <li>Numbers from YouTube that we can't confirm any more: 30 days.</li>
          <li>Backups: until they are replaced, 30 days at most.</li>
          <li>Invoices: as long as tax law asks for.</li>
        </ul>
        <p>To delete your data: “Your account” and then “Delete account”, or for a whole workspace “Settings” and then “Your data”. If you have no account, write to <Contact site={site} />.</p>
      </Part>
      <Part title="Your rights">
        <p>You can see your data, have it corrected or deleted, and take it with you. Owners download everything in their workspace under “Settings”, “Your data”. For anything else, write to us, and we answer within 30 days. If you are not happy with our answer, you can complain to the Data Protection Board of India, or to the authority where you live.</p>
        <p>ClipForge is for businesses, and not for anyone under 18.</p>
      </Part>
      <Part title="Changes">
        <p>When this page changes in a way that matters to you, we send you an email before it counts.</p>
      </Part>
    </Text>
  )
}
