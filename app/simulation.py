from __future__ import annotations
import ast, math, random, statistics
from typing import Any
from .utils import percentile

class SimulationError(ValueError): pass

_ALLOWED_BINARY={ast.Add:lambda a,b:a+b,ast.Sub:lambda a,b:a-b,ast.Mult:lambda a,b:a*b,ast.Div:lambda a,b:a/b,ast.Pow:lambda a,b:a**b,ast.Mod:lambda a,b:a%b}
_ALLOWED_UNARY={ast.UAdd:lambda a:+a,ast.USub:lambda a:-a}
_ALLOWED_FUNCTIONS={"abs":abs,"min":min,"max":max,"sqrt":math.sqrt,"log":math.log,"exp":math.exp,"round":round}

def evaluate_formula(expression: str, variables: dict[str,float]) -> float:
    if not isinstance(expression,str) or len(expression)>240: raise SimulationError("La fórmula debe tener como máximo 240 caracteres.")
    try: tree=ast.parse(expression,mode="eval")
    except SyntaxError as exc: raise SimulationError("La fórmula no tiene sintaxis matemática válida.") from exc
    nodes=list(ast.walk(tree))
    if len(nodes)>80: raise SimulationError("La fórmula es demasiado compleja.")
    def visit(node,depth=0):
        if depth>12: raise SimulationError("La fórmula excede la profundidad permitida.")
        if isinstance(node,ast.Expression): return visit(node.body,depth+1)
        if isinstance(node,ast.Constant) and isinstance(node.value,(int,float)) and not isinstance(node.value,bool):
            v=float(node.value)
            if not math.isfinite(v) or abs(v)>1e100: raise SimulationError("Constante no finita o fuera del rango numérico permitido (±1e100).")
            return v
        if isinstance(node,ast.Name):
            if node.id not in variables: raise SimulationError(f"Variable no definida: {node.id}")
            raw=variables[node.id]
            if isinstance(raw,bool) or not isinstance(raw,(int,float)):
                raise SimulationError(f"La variable {node.id} debe ser numérica en JSON; no se convierten cadenas ni booleanos.")
            value=float(raw)
            if not math.isfinite(value) or abs(value)>1e100: raise SimulationError(f"La variable {node.id} no es finita o supera ±1e100.")
            return value
        if isinstance(node,ast.BinOp) and type(node.op) in _ALLOWED_BINARY:
            left=visit(node.left,depth+1); right=visit(node.right,depth+1)
            if isinstance(node.op,ast.Pow) and abs(right)>12: raise SimulationError("El exponente absoluto máximo es 12.")
            try: value=_ALLOWED_BINARY[type(node.op)](left,right)
            except (ZeroDivisionError,OverflowError,ValueError) as exc: raise SimulationError(f"Operación matemática inválida: {exc}") from exc
            if not math.isfinite(value) or abs(value)>1e100: raise SimulationError("Resultado fuera del rango numérico permitido.")
            return value
        if isinstance(node,ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY: return _ALLOWED_UNARY[type(node.op)](visit(node.operand,depth+1))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in _ALLOWED_FUNCTIONS and not node.keywords:
            args=[visit(a,depth+1) for a in node.args]
            try: value=float(_ALLOWED_FUNCTIONS[node.func.id](*args))
            except (ValueError,TypeError,OverflowError) as exc: raise SimulationError(f"Función matemática inválida: {exc}") from exc
            if not math.isfinite(value) or abs(value)>1e100: raise SimulationError("La fórmula produjo un valor no finito o fuera del rango ±1e100.")
            return value
        raise SimulationError(f"Elemento no permitido en fórmula: {type(node).__name__}.")
    try: return float(visit(tree))
    except (TypeError,ValueError) as exc:
        if isinstance(exc,SimulationError): raise
        raise SimulationError(f"No se pudo evaluar la fórmula: {exc}") from exc

def _strict_number(spec: dict[str, Any], key: str) -> float:
    value = spec.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SimulationError(f"El parámetro {key!r} debe ser un número JSON, no texto ni booleano.")
    number = float(value)
    if not math.isfinite(number) or abs(number) > 1e100:
        raise SimulationError(f"El parámetro {key!r} debe ser finito y no superar 1e100 en valor absoluto.")
    return number


def sample_distribution(spec: dict[str,Any], rng: random.Random) -> float:
    if not isinstance(spec,dict): raise SimulationError("Cada distribución debe ser un objeto JSON.")
    kind=spec.get("distribution")
    try:
        if kind=="fixed": v=_strict_number(spec,"value")
        elif kind=="uniform":
            a,b=_strict_number(spec,"low"),_strict_number(spec,"high")
            if a>b: raise SimulationError("En uniforme, low debe ser <= high.")
            v=rng.uniform(a,b)
        elif kind=="triangular":
            a,m,b=_strict_number(spec,"low"),_strict_number(spec,"mode"),_strict_number(spec,"high")
            if not a<=m<=b or a==b: raise SimulationError("Triangular exige low <= mode <= high y low < high.")
            v=rng.triangular(a,b,m)
        elif kind=="normal":
            mu,sd=_strict_number(spec,"mean"),_strict_number(spec,"sd")
            if sd<0: raise SimulationError("La desviación estándar no puede ser negativa.")
            v=rng.gauss(mu,sd)
        elif kind=="pert":
            a,m,b=_strict_number(spec,"low"),_strict_number(spec,"mode"),_strict_number(spec,"high")
            if not a<=m<=b or a==b: raise SimulationError("PERT exige low <= mode <= high y low < high.")
            alpha=1+4*(m-a)/(b-a); beta=1+4*(b-m)/(b-a)
            v=a+(b-a)*rng.betavariate(alpha,beta)
        else: raise SimulationError(f"Distribución no admitida: {kind}")
    except SimulationError:
        raise
    except (KeyError,TypeError,ValueError) as exc: raise SimulationError(f"Parámetros faltantes o inválidos para distribución {kind}.") from exc
    if not math.isfinite(v) or abs(v)>1e100: raise SimulationError("La distribución generó un valor no finito o fuera del rango ±1e100.")
    return v

def _summary(values: list[float], threshold: float | None=None) -> dict:
    if not values: raise SimulationError("No hay resultados numéricos.")
    vals=sorted(values)
    out={"iterations":len(vals),"mean":statistics.fmean(vals),"median":statistics.median(vals),
         "stdev":statistics.stdev(vals) if len(vals)>1 else 0.0,"min":vals[0],"max":vals[-1],
         "p5":percentile(vals,.05),"p50":percentile(vals,.50),"p95":percentile(vals,.95)}
    if threshold is not None: out["probability_above_threshold"]=sum(v>threshold for v in vals)/len(vals)
    return out

def _histogram(values: list[float], bins: int=30) -> list[dict]:
    low=min(values); high=max(values)
    if low==high: return [{"lower":low,"upper":high,"count":len(values)}]
    width=(high-low)/bins; counts=[0]*bins
    for value in values:
        idx=min(bins-1,int((value-low)/width)); counts[idx]+=1
    return [{"lower":low+i*width,"upper":low+(i+1)*width,"count":counts[i]} for i in range(bins)]

def monte_carlo(expression: str, variables: dict[str,dict], iterations: int=10000, seed: int=42, threshold: float | None=None) -> dict:
    if isinstance(iterations,bool) or not isinstance(iterations,int) or not 100<=iterations<=50000:
        raise SimulationError("Las iteraciones deben ser un entero entre 100 y 50 000 para mantener acotados los recursos.")
    if isinstance(seed,bool) or not isinstance(seed,int) or not 0<=seed<=2**63-1:
        raise SimulationError("La semilla debe ser un entero entre 0 y 2^63-1.")
    if not isinstance(variables,dict) or not variables or len(variables)>15:
        raise SimulationError("Define entre 1 y 15 variables en un objeto JSON para mantener acotado el consumo de memoria.")
    if any(not isinstance(k,str) or not k.isidentifier() for k in variables):
        raise SimulationError("Los nombres de variables deben ser identificadores simples (ej. cost, quantity).")
    if threshold is not None and (isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or not math.isfinite(float(threshold))):
        raise SimulationError("El umbral debe ser un número finito.")
    rng=random.Random(seed); results=[]; samples={k:[] for k in variables}
    for _ in range(int(iterations)):
        vals={k:sample_distribution(spec,rng) for k,spec in variables.items()}
        result=evaluate_formula(expression,vals)
        results.append(result)
        for k,v in vals.items(): samples[k].append(v)
    return {"summary":_summary(results,float(threshold) if threshold is not None else None),"histogram":_histogram(results),"seed":seed,"iterations":iterations,"formula":expression,
            "distributions":variables,"sample_preview":results[:20],"variable_summary":{k:_summary(v) for k,v in samples.items()},
            "interpretation":"Resultados simulados condicionados a las distribuciones, parámetros y fórmula elegidos; no son observaciones ni predicciones garantizadas."}

def deterministic_scenarios(expression: str, scenarios: dict[str,dict[str,float]]) -> dict:
    if not isinstance(scenarios,dict) or len(scenarios)<2 or len(scenarios)>20: raise SimulationError("Define entre 2 y 20 escenarios en un objeto JSON.")
    if any(not isinstance(name,str) or not name.strip() or not isinstance(values,dict) for name,values in scenarios.items()):
        raise SimulationError("Cada escenario necesita un nombre y un objeto de variables.")
    out={}
    for name,vals in scenarios.items(): out[name]={"inputs":vals,"result":evaluate_formula(expression,vals)}
    base=out.get("base") or next(iter(out.values()))
    baseline=base["result"]
    for item in out.values(): item["difference_from_base"]=item["result"]-baseline
    return {"formula":expression,"scenarios":out,"interpretation":"Escenarios deterministas: los resultados dependen enteramente de las entradas y de la fórmula declarada."}

def sensitivity(expression: str, baseline: dict[str,float], ranges: dict[str,dict[str,float]], steps: int=11) -> dict:
    if isinstance(steps,bool) or not isinstance(steps,int) or steps<3 or steps>101: raise SimulationError("Los pasos de sensibilidad deben ser un entero entre 3 y 101.")
    if not isinstance(baseline,dict) or not isinstance(ranges,dict) or not ranges or len(baseline)>15 or len(ranges)>15:
        raise SimulationError("Define valores base y entre 1 y 15 rangos de sensibilidad.")
    base=evaluate_formula(expression,baseline); result={}
    for key,spec in ranges.items():
        if key not in baseline: raise SimulationError(f"Variable de sensibilidad no definida: {key}")
        if not isinstance(spec,dict):
            raise SimulationError(f"Rango inválido para {key}.")
        low,high=_strict_number(spec,"low"),_strict_number(spec,"high")
        if low>high: raise SimulationError(f"Rango inválido para {key}.")
        points=[]
        for i in range(steps):
            val=low+(high-low)*i/(steps-1); values=dict(baseline); values[key]=val
            y=evaluate_formula(expression,values)
            points.append({"value":val,"result":y,"delta":y-base})
        result[key]={"low":low,"high":high,"impact_range":max(p["result"] for p in points)-min(p["result"] for p in points),"points":points}
    return {"formula":expression,"baseline":baseline,"baseline_result":base,"sensitivity":result,
            "ranking":sorted(result,key=lambda k:result[k]["impact_range"],reverse=True),
            "interpretation":"Sensibilidad univariada: cambia una variable cada vez y mantiene las demás en su valor base."}
