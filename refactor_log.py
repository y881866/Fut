# refactor_log.py
class RefactorLog:
    """記錄重構過程"""
    def __init__(self):
        self.steps = []
        self.issues = []
        
    def step_complete(self, step_name, status="✅"):
        self.steps.append(f"{status} {step_name}")
        
    def issue_found(self, issue):
        self.issues.append(f"⚠️ {issue}")
        
    def save(self):
        with open('refactor_log.txt', 'w') as f:
            f.write("重構步驟記錄：\n")
            for step in self.steps:
                f.write(f"{step}\n")
            f.write("\n發現的問題：\n")
            for issue in self.issues:
                f.write(f"{issue}\n")

refactor_log = RefactorLog()