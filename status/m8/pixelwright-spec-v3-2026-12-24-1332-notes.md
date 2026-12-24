# Specification notes

_Exported 2026-12-24 · 4 notes._

> Send this file back to continue the review. Notes are embedded as data at the bottom
> so importing this file restores them in the reader.

## Spec

**Decisions**  `SPEC › Decisions`
> ¶ _“Judged by the agent, from a written checklist: a door leads somewhere and a window has …”_
>
> We could also start with a top and/or front or section views of a building. That depends on how the user wants to work.

**Decisions**  `SPEC › Decisions`
> A question: should we work the game as a 3D world and convert it to 2D? It could help with characters movement and lighting... It's not too orthodox, but we are ttrying to get a nice, pixel-art game result and the means should not be a problem.
> Another thing about lighting: I understand we should be able to use the same color ramp to light or shadow it, not adding new colors to the 256 from the scene just because of shadows and lights, right?

**Open questions**  `SPEC › Open questions`
> ¶ _“Q1 Learning from the classics. The proposal is to study real screens (LucasArts, Sierra…”_
>
> Yes. Maybe we should have already done a massive image research for some of the existing pw tools (colors, ramps, styles...).

**Open questions**  `SPEC › Open questions`
> ¶ _“Q2 The desktop app. pw open opens a window that shows a project's images, compares vers…”_
>
> Ok, let's freeze it by now. We should know if agents other than Claude can work correctly just with the CLI or raw tooling and show results to the user the right way. Otherwise, opening images in the pw app by the agent could be another approach, but then the agent must have access to the user's computer, si it could be worse.

<!-- SPEC-NOTES-DOC pixelwright-spec-v3 -->
<!-- review-notes {"v":1,"page":"pixelwright-spec-v3","built":"2026-12-24T12:09Z","source":"c890b9beeb64ff2a44a15e6ad4c5be2b6503de6847ae82ae8e81c493e83f7a79","items":{"s-spec-decisions":{"verdict":null,"note":"A question: should we work the game as a 3D world and convert it to 2D? It could help with characters movement and lighting... It's not too orthodox, but we are ttrying to get a nice, pixel-art game result and the means should not be a problem.\nAnother thing about lighting: I understand we should be able to use the same color ramp to light or shadow it, not adding new colors to the 256 from the scene just because of shadows and lights, right?","blocks":[{"quote":"Judged by the agent, from a written checklist: a door leads somewhere and a window has …","note":"We could also start with a top and/or front or section views of a building. That depends on how the user wants to work."}]},"s-spec-open-questions":{"verdict":null,"note":"","blocks":[{"quote":"Q1 Learning from the classics. The proposal is to study real screens (LucasArts, Sierra…","note":"Yes. Maybe we should have already done a massive image research for some of the existing pw tools (colors, ramps, styles...)."},{"quote":"Q2 The desktop app. pw open opens a window that shows a project's images, compares vers…","note":"Ok, let's freeze it by now. We should know if agents other than Claude can work correctly just with the CLI or raw tooling and show results to the user the right way. Otherwise, opening images in the pw app by the agent could be another approach, but then the agent must have access to the user's computer, si it could be worse."}]}}} -->
<!-- SPEC-NOTES-DATA
{"s-spec-decisions~d0xvi":"We could also start with a top and/or front or section views of a building. That depends on how the user wants to work.","s-spec-decisions~d0xvi~q":"Judged by the agent, from a written checklist: a door leads somewhere and a window has …","s-spec-decisions":"A question: should we work the game as a 3D world and convert it to 2D? It could help with characters movement and lighting... It's not too orthodox, but we are ttrying to get a nice, pixel-art game result and the means should not be a problem.\nAnother thing about lighting: I understand we should be able to use the same color ramp to light or shadow it, not adding new colors to the 256 from the scene just because of shadows and lights, right?","s-spec-open-questions~1syumul":"Yes. Maybe we should have already done a massive image research for some of the existing pw tools (colors, ramps, styles...).","s-spec-open-questions~1syumul~q":"Q1 Learning from the classics. The proposal is to study real screens (LucasArts, Sierra…","s-spec-open-questions~12z6cn6":"Ok, let's freeze it by now. We should know if agents other than Claude can work correctly just with the CLI or raw tooling and show results to the user the right way. Otherwise, opening images in the pw app by the agent could be another approach, but then the agent must have access to the user's computer, si it could be worse.","s-spec-open-questions~12z6cn6~q":"Q2 The desktop app. pw open opens a window that shows a project's images, compares vers…"}
-->