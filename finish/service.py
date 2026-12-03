from finish.assembly import assemble_halves
from finish.evidence import FinishConflict, verify_halves


class FinishService:
    def __init__(self, rounds, stations, records):
        self.rounds = rounds
        self.stations = stations
        self.records = records

    def finish_round(self, round_id, left_request, right_request):
        offer = self.rounds.get_round(round_id)
        proof = self.rounds.proofs.read_proof(offer.proof_id)
        halves = verify_halves(offer, proof, self.rounds.publication, self.stations, left_request, right_request)
        assembly = assemble_halves(halves, proof)
        if not assembly.meets_target:
            raise FinishConflict('实装观察色不在冻结目标区间内')
        return self.records.seal(assembly)

    def get_archived_sample(self, record_id):
        return self.records.read_record(record_id)
