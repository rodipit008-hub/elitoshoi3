"""Solution verification module — checks correctness of computed results."""



from bot.solver.engine import execute_sympy_code


class VerificationResult:
    """Outcome of a verification check."""

    def __init__(
        self,
        is_correct: bool,
        method: str,
        details: str = "",
        latex_check: str = "",
    ):
        self.is_correct = is_correct
        self.method = method
        self.details = details
        self.latex_check = latex_check

    def __repr__(self) -> str:
        status = "✅" if self.is_correct else "❌"
        return f"Verification({status} {self.method}: {self.details})"


def verify_solution(verification_code: str) -> VerificationResult:
    """Run LLM-generated verification code.

    The verification code should set a variable ``verified`` to True/False
    and optionally ``verification_details`` with an explanation string,
    and ``verification_latex`` with LaTeX for the check.
    """
    exec_result = execute_sympy_code(verification_code)

    if not exec_result.success:
        return VerificationResult(
            is_correct=False,
            method="code_execution",
            details=f"Ошибка при проверке: {exec_result.error}",
        )

    verified = exec_result.variables.get("verified")
    details = exec_result.variables.get(
        "verification_details", "Проверка выполнена"
    )
    latex_check = exec_result.variables.get("verification_latex", "")

    if verified is None:
        return VerificationResult(
            is_correct=False,
            method="code_execution",
            details="Код проверки не установил переменную 'verified'",
        )

    return VerificationResult(
        is_correct=bool(verified),
        method="sympy_verification",
        details=str(details),
        latex_check=str(latex_check) if latex_check else "",
    )


def build_verification_prompt_hint(problem_type: str) -> str:
    """Return a hint the LLM can use when generating verification code."""
    hints = {
        "equation": (
            "Подставьте найденные корни обратно в уравнение и проверьте, "
            "что левая часть равна правой."
        ),
        "derivative": (
            "Вычислите производную заново с помощью diff() и сравните "
            "с полученным результатом через simplify(result - expected) == 0."
        ),
        "integral": (
            "Продифференцируйте полученный интеграл и сравните с подынтегральной "
            "функцией. Для определённого интеграла проверьте числовое значение."
        ),
        "limit": (
            "Вычислите предел численно, подставив значения, близкие к точке, "
            "и сравните с аналитическим ответом."
        ),
        "linear_system": (
            "Подставьте найденные значения переменных во все уравнения системы "
            "и проверьте, что каждое уравнение выполняется."
        ),
        "matrix": (
            "Проверьте результат, используя свойства матриц "
            "(например, det(A)*det(B) == det(A*B))."
        ),
        "ode": (
            "Подставьте найденное решение (и его производные) в исходное "
            "дифференциальное уравнение и упростите до нуля."
        ),
        "probability": (
            "Проверьте, что вероятности лежат в [0, 1] и что сумма "
            "вероятностей полной группы равна 1."
        ),
        "series": (
            "Сравните несколько первых членов ряда с точными значениями функции "
            "в нескольких точках."
        ),
    }
    return hints.get(
        problem_type,
        "Проверьте результат подстановкой или альтернативным методом.",
    )
