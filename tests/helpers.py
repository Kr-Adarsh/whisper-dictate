class Field:
    def __init__(self):
        self.value = "before | after"
        self.position = 7
        self.focus = True
        self.selection = False

    def read(self): return self.value
    def caret(self): return self.position
    def selected(self): return self.selection
    def focused(self): return self.focus
    def set_caret(self, offset): self.position = offset
    def replace_range(self, start, end, text): self.value = self.value[:start] + text + self.value[end:]
