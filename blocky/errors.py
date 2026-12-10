# Error class used by all phases of the compiler (lexer, parser, ...)

class BlockyError(Exception):
    def __init__(self, phase, message, line, col):
        super().__init__(message)
        self.phase = phase      # which phase found the error, e.g. "lexer"
        self.message = message
        self.line = line
        self.col = col

    def show(self, source, filename):
        # print the error with the line of code and a ^ under the problem
        code_line = source.splitlines()[self.line - 1] if self.line <= len(source.splitlines()) else ""
        return (f"{filename}:{self.line}:{self.col}: {self.phase} error: {self.message}\n"
                f"    {code_line}\n"
                f"    {' ' * (self.col - 1)}^")

    def __str__(self):
        return f"{self.line}:{self.col}: {self.phase} error: {self.message}"