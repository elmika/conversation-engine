# One public product name, "Learn with AI"; code names describe layers

The project went by four names: SkillForge (CV, consent screen), "Learn with AI" (what it's called out loud), `conversation-engine` (GitHub repo, browser tab) and `learning-platform` (local checkout, Fly app). We split the problem in two. The **product** has one public name, **Learn with AI**, used in the UI, the consent screen, the CV and demos; SkillForge read as too techy. **Code** names describe layers rather than the product: `conversation-engine` is accurate for layer 1 (the generic chat engine) and is misleading only when used as the product name.

## Consequences

- Visible strings ("Conversation Engine" in the tab title, "SkillForge" on the consent screen) move to "Learn with AI". The consent text change follows the consent-screen rule.
- Renaming the GitHub repo or the Fly apps is outward-facing and breaks links and deploys. It's a separate step for the owner, not implied by this decision.
