class Student:
    MAX_COURSES = 5

    def __init__(self, name):
        self.name = name
        self.courses = []

    def enroll(self, course):
        """Enroll in at most five distinct courses.

        Return True on enrollment and False for a duplicate or full schedule.

        >>> s = Student("a"); s.enroll("m")
        True
        """
        if course in self.courses:
            return False
        if len(self.courses) >= self.MAX_COURSES:
            return False
        self.courses.append(course)
        return True
