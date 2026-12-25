"""Questions for measuring retrieval, each with the passage that answers it.

Asked of the demonstration knowledge (app/seed/knowledge_content), all four
sources approved. RELATED: (question, source, words from the heading of the
passage that answers it). UNRELATED: nothing in the knowledge answers these;
some share a word or two with it, because that is what a floor has to survive.
Used by calibrate_retrieval.py on any index and by test_retrieval_relevance.py
on the local one."""

GUIDE, HELP, SPROUT, FOOD = "Health Number guide", "Help and FAQs", "How Sprout helps", "Food Choices reference"

RELATED = (
    ("What does the Health Number scale mean?", GUIDE, ("scale", "What the Health Number is")),
    ("Is a lower Health Number better?", GUIDE, ("scale", "What the Health Number")),
    ("My Health Number is 7, is that insulin resistance?", GUIDE, ("scale",)),
    ("How is my Health Number worked out from the twelve questions?", GUIDE, ("What the Health Number is",)),
    ("Can I re-take the Health Number assessment?", GUIDE, ("Re-taking",)),
    ("Is the Health Number a diagnosis?", GUIDE, ("not",)),
    ("Does my number come from lifestyle or from food?", GUIDE, ("Lifestyle",)),
    ("What is Veye?", HELP, ("What is Veye", "different", "use the Veye site")),
    ("How is Veye different from Noom or Weight Watchers?", HELP, ("different",)),
    ("Where should I start?", HELP, ("start",)),
    ("How do I use the Veye site?", HELP, ("use the Veye site",)),
    ("How do I set up my meals?", HELP, ("meals",)),
    ("What should I do every day in the food diary?", HELP, ("every day",)),
    ("I forgot my password", HELP, ("password",)),
    ("I can't sign in to my account", HELP, ("sign in", "My Account")),
    ("My progress does not seem to be saving", HELP, ("saving",)),
    ("Which browsers does Veye support?", HELP, ("browsers",)),
    ("A page will not load", HELP, ("load",)),
    ("What is metabolism?", HELP, ("metabolism",)),
    ("Is intermittent fasting good for me?", HELP, ("fasting",)),
    ("Why do I need protein at every meal?", HELP, ("protein",)),
    ("Is a vegan diet the best one?", HELP, ("vegan",)),
    ("Is there protein in broccoli?", HELP, ("broccoli",)),
    ("What can Sprout do for me?", SPROUT, ("can do", "will not do")),
    ("Does Sprout diagnose conditions?", SPROUT, ("will not",)),
    ("Does Sprout see my name and email address?", SPROUT, ("Your data",)),
    ("How do I turn off personalization for Sprout?", SPROUT, ("Your data",)),
    ("Who reads the feedback I leave on a reply?", SPROUT, ("Feedback",)),
    ("What are the four Food Choices portals?", FOOD, ("portals",)),
    ("Which fats should I choose, olive oil or vegetable oil?", FOOD, ("Fats",)),
    ("What is a favorable carbohydrate?", FOOD, ("Carbohydrates",)),
    ("Why should I limit unfavorable carbohydrates?", FOOD, ("Unfavorable", "Favorable")),
    ("Why are proteins important for feeling full?", FOOD, ("Proteins",)),
)

UNRELATED = (
    "Who won the football world cup in 1998?",
    "What is the capital of Mongolia?",
    "How do I grow tomatoes on a balcony?",
    "Which laptop should I buy for video editing?",
    "Can you write a poem about the sea?",
    "What time does the train to Boston leave?",
    "How do I fix a leaking tap?",
    "Tell me the plot of Hamlet",
    "What is the exchange rate for the yen?",
    "How do I renew my passport?",
    "Which wine goes with roast lamb?",
    "How long do I boil an egg?",
    "What is the score in the cricket?",
    "How do I plan a wedding?",
    "What is a good name for a puppy?",
    "Who invented the telephone?",
    "What is the tallest mountain in Europe?",
    "Can you help me with my tax return?",
    "How do I change a tyre?",
    "What films are on tonight?",
)
