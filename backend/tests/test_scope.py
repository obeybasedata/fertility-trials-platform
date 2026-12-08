"""Fertility keyword scope: whole-word acronyms and the cardiology meaning of "IVF"."""
import unittest

from app.agents.base import matches_fertility_terms


class ScopeTests(unittest.TestCase):
    def test_fertility_texts_match(self):
        for text in ("ICSI versus IVF in non-male factor infertility", "Letrozole for IUI cycles",
                     "Luteal phase support after in vitro fertilization", "Azoospermia treatment with hCG"):
            self.assertTrue(matches_fertility_terms(text), text)

    def test_cardiology_ivf_is_rejected(self):
        for text in ("The QUEEN-IVF trial: Quinidine versus verapamil in short-coupled idiopathic ventricular fibrillation",
                     "The RIME-IVF study - Investigation of RIsk factors in out-of-hospital cardiac arrest"):
            self.assertFalse(matches_fertility_terms(text), text)

    def test_acronyms_need_whole_words(self):
        self.assertFalse(matches_fertility_terms("Survival after IVFX-ray contrast"))

    def test_fertility_term_wins_over_clash(self):
        self.assertTrue(matches_fertility_terms("Arrhythmia risk in women undergoing IVF for infertility"))


if __name__ == "__main__":
    unittest.main()
