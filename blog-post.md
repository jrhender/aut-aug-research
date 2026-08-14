## Summary

The interaction mode used by human workers with AI (using it to automate their tasks or augment them for tasks completion) could have a large effect on AI's overall impact on the economy.
An open question in this area to what extent interaction mode is a property of the task.

I studied this question by comparing the interaction mode found in the chats logs in WildChat, a public dataset, with the interaction mode reported by the Anthropic Economic Index.
The study did not find evidence of interaction mode being a property of task: the rank of the tasks by their automation/augmentation rate did not correlate between datasets.

This result does not rule out that some tasks are more amenable to a given interaction mode; however it suggests that task alone cannot predict the interaction mode used (relative to other tasks).

This results suggests that the interaction mode is not pre-determined for a given economic task;
There may be room for influencing the mode that workers use within a given AI deployment, thereby steering the broader economic impact of AI.

## The importance of AI interaction mode

AI may have a transformative effect on the economy over the next 10 years, particularly on labour markets.
AI may bring risks, such as large-scale job displacement, as well as opportunities such as major gains in living standards[^1].
One way that we might hope to guide the effect of AI on labour markets is by influencing whether workers interact with AI in an augmentative or automative mode.

## Is interaction mode a feature of the task?

To guide these efforts, a useful question is to what extent interaction mode is a property of the task vs depending on features of the deployment such as the model or coding harness used.

One previous study which has analyzed the interfacion modes with AI is the Anthropic Economic Index (AEI).
The AEI analyzes the economic impacts of Claude and has published reports periodically, most recently publishing May 2026 data.
They have published measures of the rate of automation and augmentation for economic tasks using the O*NET database, across multiple time periods and between the Claude.ai product and Anthropic's first party API.

However, a comparison with a non-Anthropic dataset provides better evidence as it would represent a significantly different deployment context.
For this study the WildChat dataset was used because classifications of the chats into O*NET tasks was pre-existing.
An LLM judge was given the same prompt as was used by AEI to classify a sample of WildChat conversations into one of five modes:
Directive and Feedback Loop are automative; Task Iteration, Learning and Validation are augmentative.

## Ranking by task finds no effect

Using Spearman's rank correlation statistic (rho), calculated relative to the Claude.ai's May 2026 data, yielded the following results:
(see out/rank_correlations_h2_tasks.csv)

The nearly zero Spearman rho for the Wildchat comparison means that this study was unable to find an effect the task predicts the augmentation share relative to other tasks for a given AI deployment.

[What do the other statistics mean]

### WildChat 

## Ranking by work activity may suggest a moderate effect

Although no effect was found when correlating ranks on a per-task basis across the WildChat and AEI data,
comparing augmentation share rank across generalized work activity (GWA) finds a moderate predictive effect when including all activities.
However, the effect weakens when restricting to work activity task groups with a larger number of tasks which may be due to statistical noise as the number of task groups lower or could be due to a genuine weakening of the effect.

![Work Activity Dumbell](out/figures/fig3-dumbbell-work-activity-white.svg)

The sections below discuss possible explanations for why there could be .
In general, the 

### O*NET task assignment limitation
A significant limitation of the study is the difference between the O*NET task assignment methodology used by AEI and by the Open Economic Index.
It is possible that the methodologies cause the two datasets to disagree about what task a conversation belongs to, but that the disagreement doesn't go beyond the work activity task families. 

### Conversation length predicts augmentation share
Conversation length is a strong predictor of interaction mode for the WildChat data.

turns        n     aug share
1        15099        16.4%
2-3       4012        61.7%
4-10      2735        67.8%
11+        595        63.6%

The mean number of turns for a task ranked againsts its wildchat augmentation share has a Spearman rho of 0.561.
It is possible that WildChat users tended to have shallower conversations for specific tasks than AEI users but that conversation length was more similar between the two user groups across the more general work activity task groups.

## Discussion and Future Directions

The study did not find evidence that task alone can predict the automative vs augmentation interaction mode of users relative to other tasks while finding limited evidence that the relationship between work activity and interaction mode survives across AI deployments. 

A possible reading of this result is there is room for other factors to affect whether a task is relatively augmented or automated by AI.
For example, it is possible that factors such as user interface design or the trajectory of AI model capabilities will impact interaction mode.
Further study could explore the relationship between these factors and iteraction mode as well as further clarify the relationship between task and interaction modes.
Concrete examples of directions include:
- Other augmentation vs automation taxonomies
- Other open datasets such as ShareChat


## Methodoloy and raw results

The code published on GitHub: [https://github.com/jrhender/aut-aug-research].
The raw results data is published on Hugging Face.

[^1]: https://www.wemustactnow.ai/