"""What the narrator says. One idea per line: (name, words, pause after in seconds, speaking speed).
Slow for the ideas that need a moment, quick for the ones people get right away."""
SCRIPT = [
 ("a1", "Revenue Assurance finds billing mistakes,", .10, 1.06),
 ("a2", "and fixes only the records that are wrong.", .42, 1.06),
 ("b1", "Say a company charges for every search.", .16, 1.10),
 ("b2", "One search, one line on the bill.", .50, 1.08),
 ("c1", "But some lines go missing,", .10, 1.16),
 ("c2", "some are counted twice,", .10, 1.16),
 ("c3", "and some have the wrong price.", .40, 1.16),
 ("d1", "Four searches, four lines. The total looks right.", .60, 1.0),
 ("d2", "But one is missing,", .20, .98),
 ("d3", "and one is there twice.", .65, .98),
 ("e1", "So it checks every search, one by one.", .22, 1.06),
 ("e2", "Is there a line? Only one? At the right price?", .45, 1.02),
 ("f1", "In a test with a hundred thousand made-up requests,", .10, 1.16),
 ("f2", "it caught all two hundred seventy-five mistakes.", .45, 1.08),
 ("g1", "Then it repaired just those.", .22, 1.08),
 ("g2", "That step was nine times faster than redoing the whole bill.", .28, 1.06),
 ("g3", "And both ways gave the same answer.", .32, 1.04),
 ("h1", "Every fix is written down, so anyone can check why.", .35, 1.12),
 ("i1", "So customers pay the right amount,", .10, 1.08),
 ("i2", "and the company gets paid for what it sold.", .30, 1.06),
]
LEAD = .25
