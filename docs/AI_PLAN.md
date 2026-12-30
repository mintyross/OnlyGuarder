# Plan for AI: who, what, and what came of it

Status: draft, written on 2026-12-30 against commit `fac63ac`. The owner wants all the ideas in it. The order, the numbers and the decisions in section 9 are proposals, except for the first decision, which is made. **Nothing is built, and no model has been tried.** It details phase 6 of the Roadmap and adds to it.

## The plan in short

**The home learns to tell a short story instead of showing a list of motion events:** who was there, what they did, and what was different afterwards.

> 17:04, hallway. Anna came in (sure: face). 17:06, kitchen. She opened the window (likely). The window is still open.

Three parts make this possible. A *pattern* of each person says **who**. The recognition of actions says **what**. A comparison of the room before and after says **what came of it**.

**Everything runs at home.** No picture, sound or pattern goes to a cloud, as decided on 2026-12-15. **The AI only adds information.** It never switches a camera, a recording or a protection off.

## 1. What exists today

| Part | Today | What it means for this plan |
| --- | --- | --- |
| Motion on the camera phone | Every picture is compared with the last one in 80 by 60 squares. Only the share of changed squares is kept | The place of the movement is known for a moment and then lost. Keeping it is cheap |
| Motion events on the server | Start, end and strength. They stay when the storage limit deletes the footage | The rhythm of the home can be learned from events that exist already |
| Recordings | One minute each, 15 pictures a second, with sound at 16 kHz. 480p by default, up to 1080p | Sound can be analysed. 480p is too small for most faces, see section 3 |
| Movement of the phone itself | Reported by the camera phone | Tells when a floor plan or a comparison with an older picture is no longer valid |

## 2. The tools

| Tool | What you see | Needs |
| --- | --- | --- |
| **Movement map** | Where something moved, for each hour or day. A click on the door shows every time something moved there | A new Guard version. No AI |
| **People, animals, vehicles** | Events say what moved, and alerts can leave out the cat | A small detector |
| **Tracer** | The path of a person, drawn into one still picture | The detector |
| **Listening** | An alert for breaking glass or an ordinary smoke detector | A small sound model |
| **Rhythm of the home** | *Movement in the hallway at 3:12, which never happens*, or *nobody has come home by 16:00* | Counting, no large model |
| **Patterns of persons** | A name on an event, and why | Sections 3 and 4 |
| **Actions and consequences** | What a person did and what was different afterwards | Section 5 |
| **What changed since I left?** | The room before and after, with the differences marked | The comparison of section 5 |
| **Floor plan with replay** | Dots walk through the rooms, like a board game | Tracers, and a drawing of the home |
| **A day in one minute** | Everybody who passed, at the same time in one picture, each with the time | Tracers |
| **Burglar rehearsal** | You walk through the home, and the plan shows where no camera saw you | The floor plan |
| **Search in words** | *Red jacket, hallway, Tuesday* | A model for pictures and words, on the computer |

## 3. The pattern of a person

**The idea is sound.** Research systems combine the face, the way of walking and the shape of the body, and weigh each by how well it was seen ([FarSight, 2025](https://arxiv.org/abs/2505.04616)). None of them was tested in a home like this one.

**The parts stay separate and are added up only at the end.** One mixed fingerprint would be simpler, but each part gets old at a different speed, and often one is missing. Separate parts can also say *why* the home thinks that it is Anna.

| Part | How much it says | How long it is valid | Weakness |
| --- | --- | --- | --- |
| Face | Most | Years | Needs light, closeness and a face turned to the camera |
| Clothes and hair | Much | **Only the same day** | Worthless after changing, and two similar jackets are confused |
| Height and shape | Some | Months | Needs a camera that does not move, and the floor plan |
| Way of walking | Some | Months | Needs a few seconds of free walking. Accuracy falls by over 40% from the laboratory to real places ([OpenGait](https://arxiv.org/abs/2211.06597)) |
| Habits: place and time | A hint, if the trial allows it | Weeks | See the trap below |

**The face gives the name, and the clothes carry it through the day.** Anna's face is seen well once, at the entrance. From then on, the home follows the jacket from room to room, also backwards in time. In the evening the clothes are forgotten. This way one good look is enough, and the weak cameras inside do not need to see a face.

**Three answers exist:** *sure*, *likely* and *unknown*. *Unknown* is a good answer. The home must never choose the most similar name only because it has to choose one.

### The trap in the habits

**Habits could give a stranger the wrong name.** If Anna always comes at 17:00, then a stranger at 17:00 would look a little more like Anna. The home would be least careful exactly when a burglar behaves cleverly. It would also hide what you want to know: if unusual behaviour makes the name less likely, the home says *unknown* and not *Anna does something unusual*.

The safe order is this. First the home decides who it is, from the face, the clothes, the shape and the walk. **Then** it compares with the habits of this person and reports what does not fit. The habits are part of the pattern, but they only answer the second question.

**The owner decided on 2026-12-30 to test both ways:** habits that also help with the name, and habits that do not. The trial of step 5 compares them, see section 8. Until it has a result, the safe order is used.

### One camera has to be better

A face is about 15 cm wide. At 3 metres, a phone camera sees about 4 metres of the room. This is an estimate and must be measured with the real phones.

| Recording size | Width of the face at 3 m | Enough? |
| --- | --- | --- |
| 480p, today's default | about 24 pixels | No |
| 720p | about 48 pixels | At the limit |
| 1080p | about 72 pixels | Probably |

**The entrance needs a camera with 1080p, good light and a view into the face.** The guide says to mount phones at 2 metres or higher, out of reach. From there it sees mostly hair. One camera could hang lower, or further away and opposite the door. The others can stay as they are.

## 4. How the home gets to know somebody

**A person is added by an admin, at home, and knows about it.** They walk past the cameras for a minute and look into the one at the entrance. Afterwards the home asks now and then: *Is this Anna?* Only confirmed pictures improve the pattern. If the home taught itself, one mistake would grow.

**Strangers get a number and no name**, such as *Unknown 12*. So you can see that the same person was at the door three times this week. The pattern of a stranger is deleted after 30 days, unless an admin keeps it.

## 5. Actions and their consequences

**Actions are hard to see, but consequences are easy.** On short clips of everyday actions in a real flat, published methods reached between 51 and 73% ([comparison from 2025](https://arxiv.org/html/2505.00929v1)). Whether a window is open afterwards is a much simpler question. So the plan starts from the end:

```mermaid
flowchart LR
  B["Room before"] --> C{"What is different?"}
  A["Room after"] --> C
  C --> D["The window is open"]
  T["Who was near it<br/>in between?"] --> E["Chain"]
  D --> E
  K["Action seen<br/>in the picture"] -.->|"makes it surer"| E
  E --> F["Anna opened the window,<br/>17:06, likely"]
```

**You mark the things that matter** in the picture of a camera: a door, a window, the stove, the place of the laptop. The home learns what each looks like when it is open, closed, there or gone. It does not have to understand the whole room.

**Each chain says how sure it is:**

| Word | When |
| --- | --- |
| *Seen* | The action itself is visible, and the name is sure |
| *Likely* | Only one person was near it between before and after |
| *Unclear* | Several people were near it, or the cameras have a gap. All are named, and nobody is chosen |

**The home never says more than it saw.** *Anna was the last one near the laptop* is a fact. *Anna took the laptop* is an accusation. A wrong one in a family does real harm, so every chain opens the footage with one tap.

**What you can do with the chains:**

| Example | What happens |
| --- | --- |
| Everybody has left, and the window that Anna opened is still open | A message to the phone |
| The back door opens, and no known person is near | An urgent alert |
| *Who was the last one at the back door?* | The answer with the footage |
| The stove was used, and nobody has been in the kitchen for 30 minutes | A message to the phone |

## 6. Where it runs

| Place | Work | Why |
| --- | --- | --- |
| Camera phone | Movement map, sounds, perhaps the first look for people | It has the picture first, and the server is spared. Heavy work only while it is charging |
| Home server | Rhythm, chains, patterns and all alerts | It is always on. It has a laptop processor and 8 GB of memory, so it analyses events and not every minute |
| The program on your computer | Search in words, a day in one minute, old footage | It has the strongest graphics chip, but it is often off |

**No alarm depends on the computer.** The analysis on the server is a program of its own with low priority, so recording always comes first. The speed on the server and on the phones is not known, and step 2 measures it.

**Models that fit.** The licences were read in the repositories on 2026-12-30. What the models were trained with was not checked. AGPL is excluded, as decided.

| Task | Candidate | Licence |
| --- | --- | --- |
| People, animals, vehicles | [RF-DETR](https://github.com/roboflow/rf-detr) Nano or Small, or [YOLOX](https://github.com/Megvii-BaseDetection/YOLOX) Nano | Apache 2.0 |
| Faces | YuNet and SFace from the [OpenCV Zoo](https://github.com/opencv/opencv_zoo) | MIT and Apache 2.0 |
| Sounds | [YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet), which knows *Smoke detector, smoke alarm* and *Shatter* and takes 16 kHz as the Guard records it | Apache 2.0 |
| Clothes, walk, actions, search in words | Not chosen | To be checked |

## 7. Protection

**The patterns and the rhythm are the most sensitive data in the home.** They tell a burglar who lives here and when nobody is there. A stolen password can be changed, and a face cannot.

| Rule | Reason |
| --- | --- |
| Patterns, habits and chains are only for admins, and only at home | A stolen phone must not show them |
| Patterns are encrypted, and they are in no download and in no log | The database could be copied |
| A name appears only in alerts of the Viewer app, never in Telegram | Telegram could read it |
| One button deletes a person with everything that was learned | Everybody can change their mind |
| Everybody with a pattern knows it and can see their own | Otherwise this becomes a tool to watch the family in secret |
| No patterns of guests without asking them, and for children the parents decide | They cannot decide it themselves |

**A known face opens nothing and switches nothing off.** A photo held in front of the camera could be enough to fool it. At most, an alert becomes quieter, and it stays in the list.

**The check of the Ukrainian rules** on surveillance and sound recording is still open in the Roadmap. It should be done before step 5, because patterns of faces are more than footage.

## 8. Order of work

Each step is useful alone. Before phase 6 starts, the open tests of the basics come first, as the owner wrote in *OnlyGuarder Ideas*.

| Step | What you have afterwards | It is good enough when |
| --- | --- | --- |
| 1 | **Movement map**, and search by a click in the picture | The map matches the footage in ten checked events |
| 2 | **People, animals, vehicles**, and the tracer inside one camera. Speed measured on the server and a phone | An event is analysed faster than new ones arrive |
| 3 | **Listening** for the smoke detector and breaking glass | A real test beep is found from the next room, and a normal day gives no false alarm |
| 4 | **Rhythm of the home**, without persons | It runs silently first, and its reports are compared with what really happened |
| 5 | **Patterns of persons**, first as a trial with two or three people who agreed | See below |
| 6 | **Marked things, actions and consequences** | The state of a marked door is right in 49 of 50 checks, by day and by night |
| 7 | **Floor plan, replay, a day in one minute, burglar rehearsal** | |
| 8 | **Search in words** in the program on the computer | |

**The trial of step 5 decides whether patterns are built.** It uses days that the home has not learned from, with other clothes. The most important number is how often a stranger gets the name of somebody who lives here. The goal is *never* in the trial. Many *unknown* answers are acceptable, but wrong names are not.

### The comparison in step 5: habits for the name, or not

**Both ways judge the same footage**, so only the habits make a difference. An admin says beforehand who is really in each recording.

| What is counted | Why |
| --- | --- |
| **Strangers who get the name of somebody who lives here** | The most important number |
| Persons of the trial who get the name of somebody else | The second kind of wrong name |
| Persons of the trial who stay *unknown* | Here the habits could help |
| Persons of the trial who do something unusual and become *unknown* because of it | Here the habits could hide what you want to know |

**Few strangers are needed.** The home forgets Anna's pattern for a moment, and her recordings count as those of a stranger. The same is done with each person in turn. Some real strangers who agreed are added, because people who live together often look alike or share clothes.

**The hard case is tested on purpose:** each stranger is also judged as if they had come at the usual time and place of somebody who lives here. A trial without this case would make the habits look safer than they are.

**At least 60 passes of strangers are counted for each way.** Even with no wrong name in 60, the true rate could still be up to about 5%. More passes, and more different persons, make this surer.

**The comparison does not hold up the other steps.** The home must first see the habits for some weeks, which happens in everyday use. Both ways are then judged at once from the stored recordings. Until then, the safe order is used, and step 6 can begin.

**The rule is fixed before the trial.** Habits help with the name only if they give strangers no additional wrong name, also in the hard case, and clearly fewer persons of the trial stay *unknown*. Otherwise the safe order of section 3 stays.

After step 5, the rhythm of step 4 also works for each person, and the chains of step 6 get names. Without step 5, the chains still work with *somebody*.

## 9. Decisions for the owner

**First: may habits help to give a name?** Decided on 2026-12-30: the trial of step 5 tests both ways, and the number of strangers with a wrong name decides. The recommendation was no, see section 3.

**Second: how long are strangers remembered?** Recommended: 30 days.

**Third: who gets a pattern?** Recommended: only people who live here or come often, and who agreed.

**Fourth: can one camera at the entrance hang lower and record in 1080p?** Recommended: yes. Without it, the names will mostly be *likely* or *unknown*.

**Fifth: is the order right?** Recommended: as in section 8, because the patterns need the detector of step 2.

## 10. Not known yet

How fast the models are on the home server and on old phones. How well faces are recognised with the real cameras, above all at night. Whether the way of walking is of any use in small rooms, where nobody walks far. How many weeks the rhythm needs before its reports are useful. How much storage 1080p at the entrance needs for the wanted number of days.

## Summary

Each person gets a pattern of face, clothes, shape and walk. The face gives the name, the clothes carry it through the day, and the habits show what is unusual. A trial decides whether they may also help with the name. The home compares each marked thing before and after, and connects a change with the person who was near it. It says how sure it is and shows the footage. Everything stays at home, and nothing is switched off because of a face. The first step is the movement map.
