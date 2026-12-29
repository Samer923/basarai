# Basar

Basar lets a user keep their brands in one place and generate on-brand images for them with their own AI provider accounts.

## Language

### Brands

**Brand**:
A business or product identity owned by exactly one **User**, with a name and an optional logo.
_Avoid_: Company, project, workspace

**Brand Kit**:
The answers that describe how a **Brand** looks and speaks (tagline, tone, audience, colors, words to avoid), plus a summary derived from them. A **Brand** has one.
_Avoid_: Style guide, brand profile

**User**:
A person signed in to Basar. A **User** owns **Brands**; there are no teams.
_Avoid_: Account, member, customer

### Generating

**Generation**:
One image or one video (a short clip with sound) made for a **Brand** from a prompt, a **Platform Preset** and a **Logo Mode**, together with its outcome. A video also has a length of 4, 8 or 12 seconds and may start from a **Start Image**.
_Avoid_: Render, job, asset

**Platform Preset**:
A named target format, such as an Instagram post or a TikTok video, that fixes a **Generation**'s size and shape, and whether it is an image or a video.
_Avoid_: Template, format, size

**Logo Mode**:
How a **Brand**'s logo takes part in a **Generation**: not at all, described in the prompt (for a video, shown to Google as an extra image), stamped on as a watermark, or both.

**Start Image**:
A succeeded image **Generation** of the same **Brand** that a video animates as its first frame.
_Avoid_: Source image, seed, reference

**Cost Estimate**:
What a video should add to the **User**'s own Gemini bill, from its length and Google's price per second, shown before it is made and kept with it.
_Avoid_: Price, cost, charge

**Provider Key**:
A **User**'s own API key for a provider (OpenAI or Gemini), stored for one **Brand**. **Generations** are paid for with the brand's active **Provider Key**; videos need a Gemini key on a paid plan.
_Avoid_: API key, credential, token

### Agent access

**Agent**:
An AI assistant the **User** already uses, such as Claude or Codex, that works with their **Brands** and **Generations** on their behalf through Basar's MCP server.
_Avoid_: Bot, integration, assistant

**Agent Connection**:
A **User**'s grant that lets one **Agent** act for them. The **User** can revoke it at any time.
_Avoid_: Integration, link, token
