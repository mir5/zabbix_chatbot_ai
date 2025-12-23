from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from intents import INTENT_EXAMPLES


class IntentClassifier:
    def __init__(self):
        self.examples = []
        self.labels = []
        for intent, exs in INTENT_EXAMPLES.items():
            for t in exs:
                self.examples.append(t)
                self.labels.append(intent)

        # برای فارسی محاوره‌ای و غلط تایپی: کاراکتری خیلی بهتر از word-level است
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        self.X = self.vec.fit_transform(self.examples)

    def predict(self, text: str, threshold: float = 0.25):
        q = self.vec.transform([text])
        sims = cosine_similarity(self.X, q).ravel()
        i = int(sims.argmax())
        score = float(sims[i])
        if score < threshold:
            return None, score
        return self.labels[i], score
