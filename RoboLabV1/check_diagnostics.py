"""Offline smoke check for V5. No model, browser, HTTP service or persistent user data."""
import sys


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise PermissionError("Network disabled for local check")


if __name__ == '__main__':
    sys.addaudithook(offline)
    import diagnostics
    import experiments
    import experiment_worker

    samples=[]
    def capture(**data):
        if "result" in data:
            samples.append(data)
    experiment_worker.emit=capture
    for scene,methods in [('soft',['force_limited','gentle']),('clutter',['recovery','low_release'])]:
        samples.clear()
        for method in methods:
            experiment_worker.run(scene,method,0,5)
            trial=samples[-1]
            r=trial['result']
            trial.update(method=method,seed=0,**experiments.score(scene,r))
            if scene=='clutter':
                assert len(r['trace'])==r['attempts']>0
                print(len(r['trace']), 'attempts',flush=True)
            print(method,trial['reason'],diagnostics.explain(trial)['facts'][:4],flush=True)
        print(diagnostics.compare(*samples),flush=True)
